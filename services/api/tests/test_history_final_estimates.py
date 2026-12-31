"""Accepting the estimates of several prints is one act, so it is one entry (D9).

The comb is printed in black and plate 05 of the enclosure in white, both with the estimate of
their plate. Black A has 183 g.
"""

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import ActivityEntry, ActivityResult
from filamentry.activity.models import ActivityRecord
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError
from filamentry.library import service as library
from filamentry.printer import history
from filamentry.spools import service as spools
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_printer_history_support import counts, history_of, last_of, own_texts
from tests.test_printer_results_support import Workshop, workshop
from tests.test_spools_support import hold, reserve

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]

ACCEPTED = "ledger.consumed_together"


def comb_plate(workshop: Workshop, grams: str = "10") -> UUID:
    """Three combs on a plate, a simple model."""
    workshop.model("Cable comb")

    return workshop.plate("Cable comb", "Plate 1", grams, copies=3)


def print_combs(workshop: Workshop, plate: UUID, *runs: str) -> list[UUID]:
    """Two prints of it, one after the other. ``runs``: the planned prints that they are."""
    first_run, second_run = runs or (None, None)

    return [
        workshop.observed("Comb 1", started="18:00", ended="18:30", plate_id=plate, run=first_run),
        workshop.observed("Comb 2", started="19:00", ended="19:30", plate_id=plate, run=second_run),
    ]


def _together(workshop: Workshop) -> ActivityEntry:
    with workshop.factory() as session:
        return the_entry(session, ACCEPTED)


def test_all_estimates_accepted_in_one_step_are_one_entry_of_only_the_saved_prints(
    workshop: Workshop,
) -> None:
    combs = comb_plate(workshop, "12.7")
    workshop.model("NAS enclosure", "Rail", "Frame")
    rails = workshop.plate("NAS enclosure", "Plate 05", "30", "Rail", "Frame", colour="White")
    of_comb = workshop.observed("Comb", started="18:00", ended="19:00", plate_id=combs)
    of_enclosure = workshop.observed("Rails", 2, started="19:30", ended="20:00", plate_id=rails)
    without_estimate = workshop.observed("Hook", started="21:00", ended="21:30")

    # Sent twice, like every request of the workshop.
    result = workshop.accept()

    assert result["accepted"] == [str(of_comb), str(of_enclosure)]
    entry = _together(workshop)
    accepted = "You accepted the estimates of 2 prints"
    black_a, white = workshop.spools["Black A"], workshop.spools["White"]
    check_entry(
        entry,
        reads="Accepted the estimates of 2 prints",
        under="[Cable comb] 12.7 g and [plate 05] of [NAS enclosure] 30 g.",
        linked={combs, rails, *workshop.revisions.values()},
        own={
            of_comb: ("You accepted the estimate", "Good. 12.7 g used."),
            of_enclosure: ("You accepted the estimate", "Good. 30 g used."),
            workshop.models["Cable comb"]: (
                "You accepted the estimate, revision a",
                "Good. 12.7 g used.",
            ),
            workshop.models["NAS enclosure"]: (
                "You accepted the estimate of [plate 05]",
                "Good. 30 g used.",
            ),
            black_a: (accepted, "12.7 g used"),
            white: (accepted, "30 g used"),
        },
    )
    assert without_estimate not in {item.id for item in entry.items}

    for attempt in (of_comb, of_enclosure):
        actions = [one.action for one in history_of(workshop.factory, attempt)]
        assert actions.count(ACCEPTED) == 1
        assert "ledger.consumed" not in actions

    # The grams are booked as with a result of its own.
    assert workshop.net("Black A") == Decimal("170.3")


def test_a_print_that_is_refused_is_left_out_of_the_entry(
    workshop: Workshop, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused, saved = print_combs(workshop, comb_plate(workshop))
    settle = spools.settle_attempt

    def settle_or_refuse(session: Session, actor: Any, settlement: Any) -> Any:
        if settlement.attempt_id == refused:
            raise ConflictError("Weighed during the print.", code="weigh_in_during_print")

        return settle(session, actor, settlement)

    monkeypatch.setattr(spools, "settle_attempt", settle_or_refuse)
    result = workshop.accept()
    entry = _together(workshop)

    assert result["accepted"] == [str(saved)]
    assert result["skipped"] == [{"attempt_id": str(refused), "reason": "weigh_in_during_print"}]
    assert written_out(entry.sentence) == "Accepted the estimate of [Cable comb], revision a"
    assert written_out(entry.detail) == "10 g used."
    assert refused not in {item.id for item in entry.items}


def test_nothing_accepted_is_no_entry(workshop: Workshop) -> None:
    attempt = workshop.observed("Hook", started="18:00", ended="18:30")

    result = workshop.accept(*workshop.waiting()["needs_number"])

    assert result["accepted"] == []
    assert ACCEPTED not in [one.action for one in history_of(workshop.factory, attempt)]


@pytest.mark.parametrize("changes_grams", [True, False])
def test_the_next_change_of_one_print_corrects_the_shared_entry(
    workshop: Workshop, changes_grams: bool
) -> None:
    unchanged, changed = print_combs(workshop, comb_plate(workshop))
    workshop.accept()

    if changes_grams:
        number = workshop.get(changed)["settlement_number"]
        form: dict[str, Any] = {"lines": [workshop.line("Black A", "12")], "corrects": number}
    else:
        form = {"contents": [counts(workshop.revisions["Cable comb"], 3, 0, "fit_confirmed")]}

    workshop.confirm(changed, **form)

    shared = _together(workshop)
    correction = last_of(workshop.factory, changed)
    assert written_out(correction.sentence) == "Corrected the print of [Cable comb]"
    assert correction.corrects_event_id == shared.id
    assert shared.result is ActivityResult.CORRECTED
    assert last_of(workshop.factory, unchanged).id == shared.id


def test_a_model_and_a_spool_of_several_prints_show_their_total(workshop: Workshop) -> None:
    combs = comb_plate(workshop)

    # Both prints were planned on the other spool.
    with unit_of_work(workshop.factory) as session:
        for name in ("Comb 1", "Comb 2"):
            workshop.runs[name] = uuid4()
            planned = hold(
                workshop.spools["White"], workshop.runs[name], reserved_g=5, estimate_g=4
            )
            reserve(session, planned)

    print_combs(workshop, combs, "Comb 1", "Comb 2")
    workshop.accept()

    accepted = "You accepted the estimates of 2 prints"
    own = own_texts(_together(workshop))
    assert own[workshop.models["Cable comb"]] == (accepted, "20 g used.")
    assert own[workshop.spools["Black A"]] == (accepted, "20 g used")
    assert own[workshop.spools["White"]] == (accepted, "Not used. Its 10 g is free again")


def test_the_shared_entry_ends_the_undo_of_everything_it_changed_about_each_print(
    workshop: Workshop,
) -> None:
    prints = print_combs(workshop, comb_plate(workshop))
    workshop.accept()

    with workshop.factory() as session:
        shared = session.scalars(
            select(ActivityRecord).where(ActivityRecord.action == ACCEPTED)
        ).one()

    counted_and_used = {
        value(attempt_id) for attempt_id in prints for value in (history.pieces, spools.usage_value)
    }
    comb = workshop.revisions["Cable comb"]
    assert shared.ends_undo.keys() >= {*counted_and_used, library.revision_unused(comb)}
