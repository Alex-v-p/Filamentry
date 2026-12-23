"""What an entry about a print stores beside its sentence, and which forms are a result (D9)."""

from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER, ActivityEntry, UndoAvailability
from filamentry.core.database import unit_of_work
from filamentry.library import service as library
from filamentry.library.contracts import FitNote, FitResult
from filamentry.library.revisions import local_today
from filamentry.printer.contracts import PrinterStatus
from filamentry.printer.history import RESULT_FACT
from filamentry.printer.history_format import duration_change
from tests.test_printer_fixes_support import ATTEMPTS, black_b, confirm, line, log_print, plates
from tests.test_printer_history_support import (
    Comb,
    Enclosure,
    change,
    comb,
    counts,
    enclosure,
    history_of,
    last_of,
    reads,
)
from tests.test_printer_support import Bench, bench, look, printer_settings

pytestmark = pytest.mark.postgres
__all__ = ["bench", "black_b", "comb", "enclosure", "plates", "printer_settings"]

type Factory = sessionmaker[Session]


def _part(copies: int, good: int | None, failed: int | None, fit: str) -> dict[str, Any]:
    return {"copies": copies, "good": good, "failed": failed, "fit": fit}


# --- Which form is a result -----------------------------------------------------------------------


def test_an_empty_form_leaves_no_entry(
    client: TestClient, session_factory: Factory, comb: Comb
) -> None:
    attempt = log_print(client, plate_id=str(comb.plate))
    saved = confirm(client, attempt).json()
    confirm(client, saved)

    assert [entry.action for entry in history_of(session_factory, attempt)] == ["attempt.logged"]


def test_a_duration_is_not_the_result_yet(
    client: TestClient, session_factory: Factory, comb: Comb
) -> None:
    attempt = log_print(client, plate_id=str(comb.plate))
    timed = confirm(client, attempt, elapsed_s=3600).json()
    noted = confirm(client, timed, elapsed_s=5400, notes="Slow").json()
    form = {"outcome": "succeeded"}
    saved = confirm(client, noted, **form).json()
    confirm(client, saved, **form)
    _, duration, duration_and_note, result = history_of(session_factory, attempt)

    assert reads(duration)[1] == "Print time 2 h to 1 h."
    assert reads(duration_and_note)[1] == 'Print time 1 h to 1 h 30 min. Note none to "Slow".'
    assert duration.changes["elapsed_s"] == {"from": 7200, "to": 3600, "unit": "s"}
    assert RESULT_FACT not in {**duration.facts, **duration_and_note.facts}

    # The same outcome as logged is still the owner's first answer.
    assert reads(result)[0] == "Saved the result of [Cable comb], revision a"
    assert result.facts[RESULT_FACT] == "succeeded"
    assert result.corrects_event_id is None


def test_another_outcome_after_a_duration_is_a_result_and_no_correction(
    client: TestClient, session_factory: Factory, comb: Comb
) -> None:
    attempt = log_print(client, plate_id=str(comb.plate))
    timed = confirm(client, attempt, elapsed_s=3600).json()
    confirm(client, timed, outcome="failed")
    entry = last_of(session_factory, attempt)

    assert reads(entry) == (
        "Saved the result of [Cable comb], revision a",
        "Failed. Grams unknown.",
    )
    assert entry.corrects_event_id is None


@pytest.mark.parametrize(
    ("before", "after", "text"),
    [
        (3600, 3630, "1 h to 1 h 30 s"),
        (3600, 5430, "1 h to 1 h 30 min"),
        (None, 45, "unknown to 45 s"),
    ],
)
def test_seconds_show_only_where_they_make_the_difference(
    before: int | None, after: int, text: str
) -> None:
    assert duration_change(before, after) == text


# --- Everything that changed is stored ------------------------------------------------------------


def test_logging_a_print_stores_its_note_and_duration(
    client: TestClient, session_factory: Factory, comb: Comb
) -> None:
    attempt = log_print(client, plate_id=str(comb.plate), notes="Stringing")
    without_times = log_print(client, plate_id=str(comb.plate), started_at=None)

    changes = last_of(session_factory, attempt).changes
    assert changes["notes"] == {"from": None, "to": "Stringing"}
    assert changes["elapsed_s"] == {"from": None, "to": 7200, "unit": "s"}
    assert last_of(session_factory, without_times).changes.keys() == {"state"}


def test_unlinking_and_linking_again_store_the_counts_that_go(
    client: TestClient, session_factory: Factory, comb: Comb, enclosure: Enclosure
) -> None:
    attempt = log_print(client, plate_id=str(comb.plate))
    form = {"contents": [counts(comb.revision, 3, 0, "fit_confirmed")]}
    counted = confirm(client, attempt, **form).json()
    unlinked = change(client, counted, "match/undo")
    entry = last_of(session_factory, attempt)
    on_comb = {str(comb.revision): _part(3, 3, 0, "fit_confirmed")}

    assert entry.changes["plate_id"] == {"from": str(comb.plate), "to": None}
    assert entry.changes["contents"] == {"from": on_comb, "to": {}}
    assert entry.changes["contents_known"] == {"from": True, "to": False}

    linked = change(client, unlinked, "match", plate_id=str(comb.plate))
    uncounted = {str(comb.revision): _part(3, None, None, "untested")}
    assert last_of(session_factory, attempt).changes["contents"] == {"from": {}, "to": uncounted}

    recounted = confirm(client, linked, **form).json()
    change(client, recounted, "match", plate_id=str(enclosure.plate))
    contents = last_of(session_factory, attempt).changes["contents"]

    assert contents["from"] == on_comb
    assert contents["to"].keys() == {str(enclosure.rail), str(enclosure.frame)}


def test_taking_a_counted_part_off_the_plate_stores_its_counts(
    client: TestClient, session_factory: Factory, enclosure: Enclosure
) -> None:
    attempt = log_print(client, plate_id=str(enclosure.plate))
    answers = [counts(enclosure.rail, 2, 0), counts(enclosure.frame, 0, 1, "poor_fit")]
    counted = confirm(client, attempt, contents=answers).json()
    # Two good rails don't fit on a plate with one.
    left = [{"revision_id": str(enclosure.rail), "copies": 1}]
    change(client, counted, "contents", contents=left)

    assert last_of(session_factory, attempt).changes["contents"] == {
        "from": {
            str(enclosure.rail): _part(2, 2, 0, "untested"),
            str(enclosure.frame): _part(1, 0, 1, "poor_fit"),
        },
        "to": {str(enclosure.rail): _part(1, None, None, "untested")},
    }


# --- Merging --------------------------------------------------------------------------------------


def _merge(
    client: TestClient, bench: Bench, comb: Comb, end: PrinterStatus, **form: Any
) -> dict[str, Any]:
    """A print the printer reported, merged with a confirmed one that was logged by hand."""
    bench.see(look(0, progress=0.5))
    bench.see(look(1800, end, progress=100))
    [seen] = client.get(ATTEMPTS).json()["items"]
    logged = log_print(
        client,
        plate_id=str(comb.plate),
        started_at=look(0).observed_at.isoformat(),
        ended_at=look(1860).observed_at.isoformat(),
    )
    assert confirm(client, logged, **form).status_code == 200

    return change(client, seen, "merge", other_attempt_id=logged["id"])


def test_merging_says_and_stores_the_result_that_is_taken_over(
    bench: Bench, client: TestClient, comb: Comb
) -> None:
    form: dict[str, Any] = {
        "outcome": "failed",
        "contents": [counts(comb.revision, 1, 2, "poor_fit")],
        "notes": "Warped",
    }
    # The printer was idle again, so nobody saw how it ended.
    merged = _merge(client, bench, comb, PrinterStatus.IDLE, **form)
    entry = last_of(bench.factory, merged)

    assert reads(entry)[1].endswith(". Partly good, poor fit.")
    assert entry.changes["state"] == {"from": "ended_unknown", "to": "failed"}
    assert entry.changes["notes"] == {"from": None, "to": "Warped"}
    assert entry.changes["contents"]["to"] == {str(comb.revision): _part(3, 1, 2, "poor_fit")}
    assert entry.facts[RESULT_FACT] == "failed"

    # The answer is known, so the same again is a repeat and another one a correction.
    again = confirm(client, merged, **form).json()
    assert last_of(bench.factory, merged).id == entry.id

    confirm(client, again, outcome="cancelled")
    assert last_of(bench.factory, merged).corrects_event_id == entry.id


def test_a_result_that_merging_drops_is_not_the_answer_for_the_print(
    bench: Bench, client: TestClient, comb: Comb
) -> None:
    merged = _merge(client, bench, comb, PrinterStatus.FINISHED, outcome="failed")
    entry = last_of(bench.factory, merged)

    assert reads(entry)[1].endswith(". Not kept: Failed.")
    assert "state" not in entry.changes
    assert RESULT_FACT not in entry.facts

    confirm(client, merged, outcome="succeeded")
    assert reads(last_of(bench.factory, merged))[0].startswith("Saved the result of")


# --- Older entries after a confirmation with grams ------------------------------------------------

_LEDGER_CANNOT_END_UNDO = pytest.mark.xfail(
    strict=True,
    reason="spools.contracts.PrintChanges has no ends_undo, so the ledger's entry ends no undo",
)


def _undo_after_grams(
    client: TestClient, factory: Factory, attempt: dict[str, Any], older: ActivityEntry, **form: Any
) -> UndoAvailability:
    assert confirm(client, attempt, **form).status_code == 200
    [now] = [entry for entry in history_of(factory, older.items[0].id) if entry.id == older.id]

    return now.undo.availability


@_LEDGER_CANNOT_END_UNDO
def test_marked_as_started_cannot_be_undone_after_a_result_with_grams(
    client: TestClient, session_factory: Factory, comb: Comb, black_b: UUID
) -> None:
    attempt = log_print(
        client, plate_id=str(comb.plate), status="started", ended_at=None, started_at=None
    )
    started = last_of(session_factory, attempt)
    form = {"outcome": "failed", "lines": [line(black_b, "5")]}

    assert (
        _undo_after_grams(client, session_factory, attempt, started, **form)
        is UndoAvailability.IMPOSSIBLE
    )


@_LEDGER_CANNOT_END_UNDO
def test_an_older_verdict_cannot_be_undone_after_a_fit_with_grams(
    client: TestClient, session_factory: Factory, comb: Comb, black_b: UUID
) -> None:
    attempt = log_print(client, plate_id=str(comb.plate))

    with unit_of_work(session_factory) as session:
        note = FitNote(comb.revision, FitResult.POOR_FIT, None, local_today())
        library.record_fit(session, OWNER, note)

    verdict = last_of(session_factory, comb.model)
    form = {
        "contents": [counts(comb.revision, 3, 0, "fit_confirmed")],
        "lines": [line(black_b, "12.7")],
    }

    assert (
        _undo_after_grams(client, session_factory, attempt, verdict, **form)
        is UndoAvailability.IMPOSSIBLE
    )
