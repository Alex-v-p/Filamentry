"""What the history says about prints the printer reported, on the clock of the printer (D9)."""

from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    ActivityEntry,
    ActivityFilter,
    ActivityOutcome,
    ActorType,
)
from filamentry.imports import service as imports
from filamentry.imports.contracts import MatchCandidate
from filamentry.printer.contracts import PrinterStatus
from filamentry.printer.models import Printer
from tests.test_printer_fixes_support import ATTEMPTS, black_b, line, plates
from tests.test_printer_history_support import (
    Comb,
    change,
    comb,
    history_of,
    last_of,
    reads,
    sample_comb,
)
from tests.test_printer_support import Bench, attempts_of, bench, look, printer_settings

pytestmark = pytest.mark.postgres
__all__ = ["bench", "black_b", "comb", "plates", "printer_settings", "sample_comb"]

type Factory = sessionmaker[Session]


def _seen(factory: Factory) -> list[ActivityEntry]:
    """What the printer did, oldest first."""
    with factory() as session:
        entries, _ = activity.list_events(
            session, ActivityFilter(actor_types=(ActorType.CONNECTOR,)), limit=20
        )

    return entries[::-1]


def test_a_print_that_starts_and_finishes(bench: Bench, plates: object) -> None:
    bench.see(look(0, PrinterStatus.IDLE))
    bench.see(look(60, progress=0.5))
    bench.see(look(60, progress=0.5))
    bench.see(look(120, PrinterStatus.FINISHED, progress=100))
    bench.see(look(180, PrinterStatus.FINISHED, progress=100))
    started, finished = _seen(bench.factory)

    assert reads(started) == (
        "Started printing [Bracket]",
        "Started between 18:00 and 18:01, outside Filamentry. Not linked to a model yet.",
    )
    assert reads(finished) == ("[Bracket] finished", "Not confirmed yet.")
    assert (started.occurred_at, finished.occurred_at) == (
        look(60).observed_at,
        look(120).observed_at,
    )
    assert started.outcome is finished.outcome is ActivityOutcome.SEEN
    # A real printer: nothing of this came with the demo.
    assert not started.sample and not finished.sample


@pytest.mark.parametrize(
    ("status", "sentence", "detail", "outcome"),
    [
        (
            PrinterStatus.FAILED,
            "[Bracket] failed at 51 %",
            "Reported by the printer at 18:02.",
            ActivityOutcome.FAILED,
        ),
        (
            PrinterStatus.CANCELLED,
            "[Bracket] was cancelled at 51 %",
            "Reported by the printer. The filament it used isn't known yet.",
            ActivityOutcome.CANCELLED,
        ),
    ],
)
def test_a_print_that_stopped_keeps_how_far_it_came(
    bench: Bench,
    plates: object,
    status: PrinterStatus,
    sentence: str,
    detail: str,
    outcome: ActivityOutcome,
) -> None:
    bench.see(look(0, progress=0.5))
    bench.see(look(60, progress=51))
    # This printer starts counting again when it stops.
    bench.see(look(120, status, progress=0))
    entry = _seen(bench.factory)[-1]

    assert reads(entry) == (sentence, detail)
    assert entry.outcome is outcome


@pytest.mark.parametrize(
    ("contact_lost", "detail"),
    [
        (
            True,
            "It ended between 18:01 and 18:20, while there was no contact."
            " That doesn't mean it failed.",
        ),
        (False, "It ended between 18:01 and 18:20. That doesn't mean it failed."),
    ],
)
def test_an_end_nobody_saw_stands_at_the_first_report_after_it(
    bench: Bench, plates: object, contact_lost: bool, detail: str
) -> None:
    bench.see(look(0, progress=0.5))
    bench.see(look(60, progress=51))

    if contact_lost:
        bench.see(look(600, None))

    bench.see(look(1200, PrinterStatus.IDLE))
    entry = _seen(bench.factory)[-1]

    assert reads(entry) == ("[Bracket] ended, result unknown", detail)
    assert (entry.occurred_at, entry.outcome) == (look(1200).observed_at, ActivityOutcome.SEEN)


def test_an_exact_match_is_linked_by_filamentry_on_the_printers_clock(
    bench: Bench, sample_comb: Comb, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidate = MatchCandidate(sample_comb.plate, None, (sample_comb.revision,), 1, True, ())
    monkeypatch.setattr(imports, "match_candidates", lambda session, hint: [candidate])
    bench.printer.simulated = True
    bench.see(look(0, progress=40, label=None))
    bench.see(look(60, PrinterStatus.FINISHED, progress=100, label=None))
    [attempt] = attempts_of(bench.factory)
    started, linked, finished = history_of(bench.factory, attempt.id)

    assert reads(started) == (
        "Started printing a print",
        "Started before 18:00, outside Filamentry.",
    )
    assert reads(linked) == ("Linked a print to [Cable comb]", "")
    assert reads(finished)[0] == "A print finished"
    assert (linked.actor_type, linked.occurred_at) == (ActorType.APP, look(0).observed_at)
    assert linked.undo.reason == "not_offered"
    # All of it came from the recording, and all of it is found under the model.
    assert all(entry.sample for entry in (started, linked, finished))
    assert [entry.id for entry in history_of(bench.factory, sample_comb.model)[-3:]] == [
        started.id,
        linked.id,
        finished.id,
    ]


def test_what_the_owner_says_about_a_recorded_print_is_no_sample(
    bench: Bench, client: TestClient, sample_comb: Comb
) -> None:
    bench.printer.simulated = True
    bench.see(look(0, progress=0.5))
    bench.see(look(60, PrinterStatus.FINISHED, progress=100))
    [seen] = client.get(ATTEMPTS).json()["items"]
    change(client, seen, "match", plate_id=str(sample_comb.plate))
    entry = last_of(bench.factory, seen)

    assert (entry.actor_type, entry.sample) == (ActorType.OWNER, False)
    assert entry.occurred_at > look(60).observed_at


def test_two_records_of_one_print_become_one_entry(
    bench: Bench, client: TestClient, comb: Comb, black_b: UUID
) -> None:
    bench.see(look(0, progress=0.5))
    bench.see(look(1800, PrinterStatus.FINISHED, progress=100))
    [seen] = client.get(ATTEMPTS).json()["items"]
    logged: dict[str, Any] = client.post(
        ATTEMPTS,
        json={
            "result": "failed",
            "plate_id": str(comb.plate),
            "started_at": "2026-01-15T17:00:00Z",
            "ended_at": "2026-01-15T17:31:00Z",
        },
    ).json()
    merged = change(client, seen, "merge", other_attempt_id=logged["id"])
    entry = last_of(bench.factory, merged)

    assert reads(entry)[0] == "Merged two prints of [Cable comb]"
    assert "18:00 to " in reads(entry)[1]
    assert reads(entry)[1].endswith("To confirm: Failed.")
    # Taking over the link is part of merging.
    assert [one.action for one in history_of(bench.factory, merged)] == [
        "attempt.observed",
        "attempt.state_changed",
        "attempt.merged",
    ]
    assert last_of(bench.factory, logged).id == entry.id

    change(client, merged, "confirm", result="failed", lines=[line(black_b, "10")])
    assert last_of(bench.factory, black_b).target_id == UUID(merged["id"])


def test_pausing_the_monitoring_twice_is_one_entry(
    bench: Bench, client: TestClient, plates: object
) -> None:
    bench.see(look(0, progress=0.5))

    with bench.factory() as session:
        printer_id = session.scalars(select(Printer.id)).one()

    for paused in (True, True, False):
        url = f"/api/v1/printer/printers/{printer_id}/monitoring"
        assert client.put(url, json={"paused": paused}).status_code == 200

    entries = [
        entry
        for entry in history_of(bench.factory, printer_id)
        if entry.action.startswith("printer.")
    ]
    assert [reads(entry) for entry in entries] == [
        ("Paused monitoring", ""),
        ("Started monitoring again", ""),
    ]
