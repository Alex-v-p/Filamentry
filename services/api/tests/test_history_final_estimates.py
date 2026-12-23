"""Accepting the estimates of several prints is one act, so it is one entry (D9)."""

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import ActivityEntry, ActivityResult
from filamentry.activity.models import ActivityRecord
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError
from filamentry.core.signals import Provenance
from filamentry.library import service as library
from filamentry.printer import estimates, history
from filamentry.printer.estimates import SuggestedLine
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_printer_fixes_support import (
    ATTEMPTS,
    black_b,
    confirm,
    left_on,
    line,
    log_print,
    plates,
    white,
)
from tests.test_printer_history_support import (
    Comb,
    Enclosure,
    comb,
    counts,
    enclosure,
    history_of,
    last_of,
    own_texts,
)
from tests.test_spools_support import hold, reserve

pytestmark = pytest.mark.postgres
__all__ = ["black_b", "comb", "enclosure", "plates", "white"]

type Factory = sessionmaker[Session]
type Print = dict[str, Any]

ACCEPTED = "ledger.consumed_together"


class Loaded:
    """Which spool each print used, and the estimate. A print that isn't here has none."""

    def __init__(self) -> None:
        self.of_print: dict[str, tuple[UUID, str]] = {}

    def suggestion(self, session: Session, attempt: Attempt) -> list[SuggestedLine]:
        if str(attempt.id) not in self.of_print:
            return []

        spool_id, text = self.of_print[str(attempt.id)]
        grams = Decimal(text)

        return [SuggestedLine(1, spool_id, grams, grams, Provenance.SLICER, False)]


@pytest.fixture
def loaded(monkeypatch: pytest.MonkeyPatch) -> Loaded:
    made_up = Loaded()
    monkeypatch.setattr(estimates, "suggestion", made_up.suggestion)

    return made_up


def _accept_all(client: TestClient, key: str | None = None) -> Any:
    return client.post(
        f"{ATTEMPTS}/accept-estimates", headers={"Idempotency-Key": key or str(uuid4())}
    ).json()


def _now(client: TestClient, attempt: Print) -> Print:
    saved: Print = client.get(f"{ATTEMPTS}/{attempt['id']}").json()

    return saved


def _together(factory: Factory) -> ActivityEntry:
    with factory() as session:
        return the_entry(session, ACCEPTED)


def test_all_estimates_accepted_in_one_step_are_one_entry_of_only_the_saved_prints(
    client: TestClient,
    session_factory: Factory,
    comb: Comb,
    enclosure: Enclosure,
    black_b: UUID,
    white: UUID,
    loaded: Loaded,
) -> None:
    of_comb = log_print(client, plate_id=str(comb.plate), ended_at="2026-01-16T11:00:00Z")
    of_enclosure = log_print(client, plate_id=str(enclosure.plate))
    without_estimate = log_print(client, name="Hook")
    loaded.of_print = {of_comb["id"]: (black_b, "12.7"), of_enclosure["id"]: (white, "30")}

    key = str(uuid4())
    result = _accept_all(client, key)
    assert _accept_all(client, key) == result
    _accept_all(client)

    assert result["accepted"] == [of_comb["id"], of_enclosure["id"]]
    entry = _together(session_factory)
    accepted = "You accepted the estimates of 2 prints"
    check_entry(
        entry,
        reads="Accepted the estimates of 2 prints",
        under="[Cable comb] 12.7 g and [plate 05] of [NAS enclosure] 30 g.",
        linked={comb.plate, comb.revision, enclosure.plate, enclosure.rail, enclosure.frame},
        own={
            UUID(of_comb["id"]): ("You saved the result", "Good. 12.7 g used."),
            UUID(of_enclosure["id"]): ("You saved the result", "Good. 30 g used."),
            comb.model: ("You saved the result, revision a", "Good. 12.7 g used."),
            enclosure.model: ("You saved the result of [plate 05]", "Good. 30 g used."),
            black_b: (accepted, "12.7 g used"),
            white: (accepted, "30 g used"),
        },
    )
    assert entry.undo.reason == "not_offered"
    assert UUID(without_estimate["id"]) not in {item.id for item in entry.items}

    for attempt in (of_comb, of_enclosure):
        actions = [one.action for one in history_of(session_factory, attempt)]
        assert actions == ["attempt.logged", ACCEPTED]

    # The grams are booked as with a result of its own.
    assert left_on(session_factory, black_b) == Decimal("145.3")


def test_a_print_that_is_refused_is_left_out_of_the_entry(
    client: TestClient,
    session_factory: Factory,
    comb: Comb,
    black_b: UUID,
    loaded: Loaded,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refused = log_print(client, name="Hook")
    saved = log_print(client, plate_id=str(comb.plate))
    loaded.of_print = {one["id"]: (black_b, "10") for one in (refused, saved)}
    settle = spools.settle_attempt

    def settle_or_refuse(session: Session, actor: Any, settlement: Any) -> Any:
        if str(settlement.attempt_id) == refused["id"]:
            raise ConflictError("Weighed during the print.", code="weigh_in_during_print")

        return settle(session, actor, settlement)

    monkeypatch.setattr(spools, "settle_attempt", settle_or_refuse)
    result = _accept_all(client)
    entry = _together(session_factory)

    assert result["accepted"] == [saved["id"]]
    assert written_out(entry.sentence) == "Accepted the estimate of 1 print"
    assert written_out(entry.detail) == "[Cable comb] 10 g."
    assert UUID(refused["id"]) not in {item.id for item in entry.items}


def test_nothing_accepted_is_no_entry(
    client: TestClient, session_factory: Factory, comb: Comb, loaded: Loaded
) -> None:
    attempt = log_print(client, plate_id=str(comb.plate))
    _accept_all(client)

    assert [one.action for one in history_of(session_factory, attempt)] == ["attempt.logged"]


@pytest.mark.parametrize("changes_grams", [True, False])
def test_the_next_change_of_one_print_corrects_the_shared_entry(
    client: TestClient,
    session_factory: Factory,
    comb: Comb,
    black_b: UUID,
    loaded: Loaded,
    changes_grams: bool,
) -> None:
    prints = [log_print(client, plate_id=str(comb.plate)) for _ in range(2)]
    loaded.of_print = {one["id"]: (black_b, "10") for one in prints}
    _accept_all(client)
    saved = _now(client, prints[1])

    if changes_grams:
        form: dict[str, Any] = {"lines": [line(black_b, "12")], "corrects": 1}
    else:
        form = {"contents": [counts(comb.revision, 3, 0, "fit_confirmed")]}

    assert confirm(client, saved, **form).status_code == 200

    shared = _together(session_factory)
    correction = last_of(session_factory, saved)
    assert written_out(correction.sentence) == "Corrected the print of [Cable comb]"
    assert correction.corrects_event_id == shared.id
    assert shared.result is ActivityResult.CORRECTED
    assert last_of(session_factory, prints[0]).id == shared.id


def test_a_model_and_a_spool_of_several_prints_show_their_total(
    client: TestClient,
    session_factory: Factory,
    comb: Comb,
    black_b: UUID,
    white: UUID,
    loaded: Loaded,
) -> None:
    runs = [uuid4(), uuid4()]

    with unit_of_work(session_factory) as session:
        for run_id in runs:
            reserve(session, hold(white, run_id, reserved_g=15, estimate_g=10))

    prints = [
        log_print(client, plate_id=str(comb.plate), planned_run_id=str(run_id)) for run_id in runs
    ]
    loaded.of_print = {one["id"]: (black_b, "10") for one in prints}
    _accept_all(client)

    accepted = "You accepted the estimates of 2 prints"
    own = own_texts(_together(session_factory))
    assert own[comb.model] == (accepted, "20 g used.")
    assert own[black_b] == (accepted, "20 g used")
    # Both prints were planned on the other spool.
    assert own[white] == (accepted, "Not used. Its 30 g is free again")


def test_the_shared_entry_ends_the_undo_of_everything_it_changed_about_each_print(
    client: TestClient, session_factory: Factory, comb: Comb, black_b: UUID, loaded: Loaded
) -> None:
    prints = [log_print(client, plate_id=str(comb.plate)) for _ in range(2)]
    loaded.of_print = {one["id"]: (black_b, "10") for one in prints}
    _accept_all(client)

    with session_factory() as session:
        shared = session.scalars(
            select(ActivityRecord).where(ActivityRecord.action == ACCEPTED)
        ).one()

    counted_and_used = {
        value(UUID(one["id"])) for one in prints for value in (history.pieces, spools.usage_value)
    }
    assert shared.ends_undo.keys() >= {*counted_and_used, library.revision_unused(comb.revision)}
