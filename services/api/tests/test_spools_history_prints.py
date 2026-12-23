"""What the history says about reserved and used filament: one entry per change (I272, D9)."""

from collections.abc import Sequence
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    APP,
    OWNER,
    ActivityEntry,
    ActivityFilter,
    ActivityResult,
    Actor,
    LinkedItem,
    UndoAvailability,
)
from filamentry.spools import service as spools
from filamentry.spools.contracts import PrintChanges, ReservationLine, Settlement, UsageLine
from tests.test_activity_sentences_support import check_entry, the_entry
from tests.test_spools_support import (
    AFTER_PRINT,
    PRINT_TIMES,
    add_spool,
    count_events,
    hold,
    reserve,
    used,
    weigh,
)

pytestmark = pytest.mark.postgres

ENCLOSURE = LinkedItem("model", uuid4(), "NAS enclosure")


@pytest.fixture
def black(session: Session) -> UUID:
    return add_spool(session)


@pytest.fixture
def white(session: Session) -> UUID:
    return add_spool(session, "White", 584, colour="White")


def _settle(
    session: Session,
    attempt_id: UUID,
    lines: Sequence[UsageLine],
    *,
    corrects: int | None = None,
    run_id: UUID | None = None,
    label: str | None = "Two-tone label",
    also: PrintChanges | None = None,
    simulated: bool = False,
    actor: Actor = OWNER,
) -> bool:
    settlement = Settlement(
        attempt_id=attempt_id,
        planned_run_id=run_id,
        times=PRINT_TIMES,
        lines=tuple(lines),
        request_key=str(uuid4()),
        corrects=corrects,
        label=label,
        simulated=simulated,
        also=also or PrintChanges(),
    )

    return spools.settle_attempt(session, actor, settlement).changed


# --- Reserving ----------------------------------------------------------------------------------


def _accept(
    session: Session,
    lines: Sequence[ReservationLine],
    release: Sequence[UUID] = (),
    models: Sequence[LinkedItem] = (),
) -> None:
    spools.replace_reservations(session, OWNER, release_runs=release, reserve=lines, models=models)


def test_a_plan_is_one_entry_with_a_sentence_for_each_spool(
    session: Session, black: UUID, white: UUID
) -> None:
    lines = [hold(white, uuid4(), 94) for _ in range(5)]
    lines += [hold(white, uuid4(), 95), hold(black, lines[0].planned_run_id, 8, 5, 2)]
    _accept(session, lines, models=[ENCLOSURE])
    _accept(session, lines, models=[ENCLOSURE])

    check_entry(
        the_entry(session, "reservation.created"),
        reads="Reserved 573 g for six plates of [NAS enclosure]",
        under="8 g [Black B B-01] and 565 g [White W-01].",
        linked={black, white, ENCLOSURE.id, *(line.planned_run_id for line in lines)},
        own={
            white: ("You reserved 565 g", "For six plates of [NAS enclosure]"),
            black: ("You reserved 8 g", "For one plate of [NAS enclosure]"),
        },
    )


def test_one_plate_is_called_by_its_name(session: Session, black: UUID) -> None:
    run_id = uuid4()
    _accept(session, [hold(black, run_id)])
    _accept(session, [], release=[run_id])

    check_entry(
        the_entry(session, "reservation.created"),
        reads="Reserved 150 g for [Plate 06]",
        under="150 g [Black B B-01].",
        own={black: ("You reserved 150 g", "For [Plate 06]")},
    )
    check_entry(
        the_entry(session, "reservation.released"),
        reads="Ended the reservation for [Plate 06]",
        under="150 g [Black B B-01] is free again.",
        linked={black, run_id},
        own={black: ("You released 150 g", "For [Plate 06]")},
    )


def test_a_new_plan_is_one_entry_and_not_a_release_and_a_reservation(
    session: Session, black: UUID, white: UUID
) -> None:
    kept, old, new = hold(white, uuid4(), 100), hold(black, uuid4()), hold(black, uuid4(), 120)
    _accept(session, [kept, old])
    _accept(session, [kept, new], release=[kept.planned_run_id, old.planned_run_id])

    check_entry(
        the_entry(session, "reservation.changed"),
        reads="Changed the reservation for two plates",
        under="Reserved 250 g to 220 g: 120 g [Black B B-01] and 100 g [White W-01].",
        linked={old.planned_run_id, new.planned_run_id},
        own={
            black: (
                "You changed what is reserved from 150 g to 120 g",
                "For [Plate 06]",
            )
        },
    )
    assert count_events(session, "reservation.released") == 0


def test_an_ended_print_keeps_its_filament(session: Session, black: UUID) -> None:
    run_id = uuid4()
    reserve(session, hold(black, run_id))
    spools.await_settlement(session, run_id, PRINT_TIMES)
    spools.await_settlement(session, run_id, PRINT_TIMES)
    entry = the_entry(session, "reservation.awaiting_usage")

    check_entry(
        entry,
        reads="Kept the reservation for [Plate 06]",
        under="150 g [Black B B-01]. It ended, and what it used isn't confirmed yet.",
        linked={black, run_id},
        own={black: ("Filamentry kept 150 g reserved", "For [Plate 06]")},
    )
    assert entry.actor_type is APP.type


def test_matching_a_confirmed_print_and_undoing_it(session: Session, black: UUID) -> None:
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, hold(black, run_id, 100))
    _settle(session, attempt_id, [used(black, 44)])
    spools.link_run(session, attempt_id, run_id)
    spools.unlink_run(session, attempt_id, run_id)

    check_entry(
        the_entry(session, "reservation.closed"),
        reads="Ended the reservation for [Plate 06]",
        under="100 g [Black B B-01]. The print is confirmed.",
        linked={black, run_id, attempt_id},
        own={black: ("Filamentry ended the reservation of 100 g", "For [Plate 06]")},
    )
    check_entry(
        the_entry(session, "reservation.restored"),
        reads="Reserved filament for [Plate 06] again",
        under="100 g [Black B B-01]. The print was unlinked from it.",
        linked={black, run_id, attempt_id},
        own={black: ("Filamentry reserved 100 g again", "For [Plate 06]")},
    )


def test_matching_a_print_with_unknown_grams_ends_nothing(session: Session, black: UUID) -> None:
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, hold(black, run_id, 100))
    _settle(session, attempt_id, [used(black, None)])
    spools.link_run(session, attempt_id, run_id)

    check_entry(
        the_entry(session, "reservation.closed"),
        reads="Kept the reservation for [Plate 06]",
        under="100 g [Black B B-01] stays reserved, because what it used is unknown.",
        own={black: ("Filamentry kept 100 g reserved", "For [Plate 06]")},
    )


def test_several_spools_stay_reserved(session: Session, black: UUID, white: UUID) -> None:
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, hold(black, run_id, 100), hold(white, run_id, 9, 5, 2))
    _settle(session, attempt_id, [used(black, None), used(white, None, 2)])
    spools.link_run(session, attempt_id, run_id)

    assert the_entry(session, "reservation.closed").summary.endswith(
        "100 g Black B B-01 and 9 g White W-01 stay reserved, because what it used is unknown."
    )


# --- Confirming ---------------------------------------------------------------------------------


def test_confirming_names_every_spool_and_the_one_that_was_not_used(
    session: Session, black: UUID, white: UUID
) -> None:
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, hold(black, run_id), hold(white, run_id, 9, 5, 2))
    lines = [used(black, "135.23")]
    _settle(session, attempt_id, lines, run_id=run_id)
    assert not _settle(session, attempt_id, lines, run_id=run_id)

    check_entry(
        the_entry(session, "ledger.consumed"),
        reads="Saved the result of [Two-tone label]",
        under="135.23 g of [Black B B-01] used.",
        linked={attempt_id, black, white},
        own={
            black: ("You saved the result of [Two-tone label]", "135.23 g used"),
            white: (
                "You saved the result of [Two-tone label]",
                "Not used. Its 9 g is free again",
            ),
        },
    )
    assert count_events(session, "reservation.closed") == 0


def test_unknown_grams_and_an_unknown_spool_are_said_and_never_0(
    session: Session, black: UUID
) -> None:
    _settle(session, uuid4(), [used(black, None), used(None, 12, 2)], label=None)
    entry = the_entry(session, "ledger.consumed")

    check_entry(
        entry,
        reads="Saved the result of a print",
        under="An unknown amount of [Black B B-01] and 12 g of an unknown spool used.",
        own={black: ("You saved the result of a print", "An unknown amount used")},
    )
    assert [line["grams"] for line in entry.changes["used"]["to"]] == [None, "12"]
    assert entry.facts["complete"] is False


def test_one_entry_carries_everything_the_caller_changed(session: Session, black: UUID) -> None:
    model = LinkedItem("model", uuid4(), "Cable comb")
    also = PrintChanges(
        called=t"{model}, revision b",
        result="Printed, fits.",
        changes={"good": {"from": None, "to": 2}},
        facts={"outcome": "succeeded"},
        items=(LinkedItem("plate", uuid4(), "Plate 01"),),
    )
    attempt_id = uuid4()
    _settle(session, attempt_id, [used(black, "12.7")], also=also)
    entry = the_entry(session, "ledger.consumed")

    check_entry(
        entry,
        reads="Saved the result of [Cable comb], revision b",
        under="Printed, fits. 12.7 g of [Black B B-01] used.",
        linked={attempt_id, model.id, also.items[0].id, black},
        own={black: ("You saved the result of [Cable comb], revision b", "12.7 g used")},
    )
    assert entry.changes["good"] == {"from": None, "to": 2}
    assert (entry.facts["outcome"], entry.facts["settlement_number"]) == ("succeeded", 1)

    failed = PrintChanges(called=also.called, result="Good to failed.")
    _settle(session, attempt_id, [used(black, 24)], corrects=1, also=failed)

    check_entry(
        the_entry(session, "ledger.corrected"),
        reads="Corrected the print of [Cable comb], revision b",
        under="Good to failed. 12.7 g to 24 g.",
        own={black: ("You corrected the print of [Cable comb], revision b", "12.7 g to 24 g used")},
    )


def test_a_caller_cannot_replace_what_the_settlement_records(session: Session, black: UUID) -> None:
    also = PrintChanges(changes={"net_g": {"from": None, "to": "1"}})

    with pytest.raises(ValueError, match="net_g"):
        _settle(session, uuid4(), [used(black, 1)], also=also)


@pytest.mark.parametrize("has_ended", [False, True])
def test_unknown_grams_keep_the_reservation(
    session: Session, black: UUID, white: UUID, has_ended: bool
) -> None:
    run_id = uuid4()
    reserve(session, hold(black, run_id), hold(white, run_id, 9, 5, 2))

    if has_ended:
        spools.await_settlement(session, run_id, PRINT_TIMES)

    _settle(session, uuid4(), [used(black, 135), used(None, 5, 2)], run_id=run_id)

    check_entry(
        the_entry(session, "ledger.consumed"),
        reads="Saved the result of [Two-tone label]",
        under="135 g of [Black B B-01] and 5 g of an unknown spool used."
        " 9 g [White W-01] stays reserved, because what it used is unknown.",
        linked={black, white},
        own={
            black: ("You saved the result of [Two-tone label]", "135 g used"),
            white: ("You saved the result of [Two-tone label]", "Its 9 g stays reserved"),
        },
    )


def test_a_correction_to_unknown_says_that_filament_is_reserved_again(
    session: Session, black: UUID, white: UUID
) -> None:
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, hold(black, run_id), hold(white, run_id, 9, 5, 2))
    _settle(session, attempt_id, [used(black, 135)], run_id=run_id)
    _settle(session, attempt_id, [used(black, None), used(None, 5, 2)], corrects=1)

    check_entry(
        the_entry(session, "ledger.corrected"),
        reads="Corrected the print [Two-tone label]",
        under="135 g of [Black B B-01] to an unknown amount of [Black B B-01] and 5 g of an"
        " unknown spool. 150 g [Black B B-01] and 9 g [White W-01] are reserved again, because"
        " what it used is unknown.",
        own={
            black: (
                "You corrected the print [Two-tone label]",
                "135 g to an unknown amount used",
            ),
            white: ("You corrected the print [Two-tone label]", "Its 9 g is reserved again"),
        },
    )


# --- Correcting ---------------------------------------------------------------------------------


def _entry_of(session: Session, attempt_id: UUID, action: str) -> ActivityEntry:
    [entry], _ = activity.list_events(
        session, ActivityFilter(actions=(action,), item_ids=(attempt_id,)), limit=5
    )

    return entry


def test_a_correction_points_to_the_entry_it_corrects(session: Session, black: UUID) -> None:
    attempt_id = uuid4()
    _settle(session, attempt_id, [used(black, 22)])
    first = the_entry(session, "ledger.consumed")
    _settle(session, attempt_id, [used(black, 24)], corrects=1)
    correction = the_entry(session, "ledger.corrected")

    check_entry(
        correction,
        reads="Corrected the print [Two-tone label]",
        under="22 g to 24 g.",
        linked={attempt_id, black},
        own={black: ("You corrected the print [Two-tone label]", "22 g to 24 g used")},
    )
    assert correction.corrects_event_id == first.id
    assert activity.get_event(session, first.id).result is ActivityResult.CORRECTED
    # Changed on the print itself, so the history offers no undo.
    assert correction.undo.reason == first.undo.reason == "not_offered"


def test_a_late_swap_moves_grams_between_two_spools(session: Session, black: UUID) -> None:
    other = add_spool(session, "Black C", 176)
    attempt_id = uuid4()
    _settle(session, attempt_id, [used(black, 9)])
    _settle(session, attempt_id, [used(black, 5), used(other, 4)], corrects=1)
    moved = _entry_of(session, attempt_id, "ledger.corrected")

    check_entry(
        moved,
        reads="Moved 4 g of [Two-tone label] from [Black B B-01] to [Black C B-02]",
        under="[Black B B-01]: 149 g to 153 g left. [Black C B-02]: 176 g to 172 g left.",
        linked={attempt_id, black, other},
        own={
            black: ("You corrected the print [Two-tone label]", "9 g to 5 g used"),
            other: ("You corrected the print [Two-tone label]", "None to 4 g used"),
        },
    )
    assert moved.undo.availability is UndoAvailability.POSSIBLE

    _settle(session, attempt_id, [used(black, 5), used(other, 6)], corrects=2)
    assert activity.get_event(session, moved.id).undo.reason == "changed_since"


@pytest.mark.parametrize(
    ("also", "under"),
    [
        (PrintChanges(result="Good to failed."), "Good to failed. "),
        (PrintChanges(changes={"good": {"from": 2, "to": 1}}), ""),
    ],
)
def test_a_move_with_another_change_cannot_be_undone(
    session: Session, black: UUID, also: PrintChanges, under: str
) -> None:
    """An entry is undone as a whole, and spools can't take back an outcome or a count."""
    other = add_spool(session, "Black C", 176)
    attempt_id = uuid4()
    _settle(session, attempt_id, [used(black, 9)])
    _settle(session, attempt_id, [used(black, 5), used(other, 4)], corrects=1, also=also)
    entry = the_entry(session, "ledger.corrected")

    check_entry(
        entry,
        reads="Corrected the print [Two-tone label]",
        under=f"{under}9 g of [Black B B-01] to 5 g of [Black B B-01] and 4 g of [Black C B-02].",
        linked={attempt_id, black, other},
        own={
            black: ("You corrected the print [Two-tone label]", "9 g to 5 g used"),
            other: ("You corrected the print [Two-tone label]", "None to 4 g used"),
        },
    )
    assert entry.undo.reason == "not_offered"


def test_naming_the_spool_later_is_a_correction(session: Session, black: UUID) -> None:
    attempt_id = uuid4()
    _settle(session, attempt_id, [used(None, 12)])
    _settle(session, attempt_id, [used(black, 12)], corrects=1)

    assert the_entry(session, "ledger.corrected").summary == (
        "Corrected the print Two-tone label\n12 g of an unknown spool to 12 g of Black B B-01."
    )


def test_a_correction_that_a_weighing_already_contains(session: Session, black: UUID) -> None:
    attempt_id = uuid4()
    weigh(session, black, 300, AFTER_PRINT)
    _settle(session, attempt_id, [used(black, 22, 1)])
    _settle(session, attempt_id, [used(black, 22, 3)], corrects=1)

    assert the_entry(session, "ledger.corrected").summary.endswith("The grams stay the same.")


@pytest.mark.parametrize(("actor", "sample"), [(OWNER, False), (APP, True)])
def test_a_simulated_print_says_that_no_spool_changed(
    session: Session, black: UUID, actor: Actor, sample: bool
) -> None:
    _settle(session, uuid4(), [used(black, 22)], simulated=True, actor=actor)
    entry = the_entry(session, "ledger.simulated")

    assert entry.summary.endswith(
        "22 g of Black B B-01 used. A simulated print, so no spool changed."
    )
    assert entry.sample is sample
