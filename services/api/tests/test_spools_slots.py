"""Which spool is in which slot, and since when."""

from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotChange, SlotChangeResult, SlotKind
from filamentry.spools.models import SlotInterval
from tests.test_spools_support import (
    AFTER_PRINT,
    DURING_PRINT,
    ENDED_AT,
    STARTED_AT,
    WEIGHED_AT,
    add_spool,
    count_events,
    settle,
    used,
)

pytestmark = pytest.mark.postgres

PRINTER_ID = uuid4()


def _load(
    session: Session,
    spool_id: UUID | None,
    channel: int | None,
    since: datetime | None = WEIGHED_AT,
    *,
    kind: SlotKind = SlotKind.FEEDER,
    move: bool = False,
) -> SlotChangeResult:
    return spools.assign_slot(
        session, OWNER, SlotChange(PRINTER_ID, kind, channel, spool_id, since, move)
    )


def _loaded(session: Session, at: datetime) -> dict[tuple[SlotKind, int | None], UUID | None]:
    return {
        (slot.slot_kind, slot.channel): slot.spool_id
        for slot in spools.slots_at(session, PRINTER_ID, at)
    }


def test_t5_a_spool_is_in_one_slot_at_a_time_unless_it_is_moved(session: Session) -> None:
    white = add_spool(session, "White", 584, colour="White")
    _load(session, white, 2)

    with pytest.raises(ConflictError) as refused:
        _load(session, white, 1, STARTED_AT)

    assert refused.value.code == "spool_in_other_slot"

    _load(session, white, 1, STARTED_AT, move=True)

    assert _loaded(session, WEIGHED_AT) == {(SlotKind.FEEDER, 2): white}
    assert _loaded(session, STARTED_AT) == {(SlotKind.FEEDER, 1): white}


@pytest.mark.parametrize("since", [None, WEIGHED_AT, STARTED_AT])
def test_the_same_assignment_again_changes_nothing(
    session: Session, since: datetime | None
) -> None:
    white = add_spool(session, "White", 584, colour="White")
    first = _load(session, white, 2)
    again = _load(session, white, 2, since)

    assert not again.changed
    assert again.assignment == first.assignment
    assert count_events(session, "slot.assigned") == 1


def test_empty_unknown_and_external_are_different_facts(session: Session) -> None:
    white = add_spool(session, "White", 584, colour="White")
    black = add_spool(session)
    _load(session, None, 3)
    _load(session, white, None, kind=SlotKind.EXTERNAL)
    _load(session, black, None, kind=SlotKind.UNKNOWN)

    # Slot 4 is missing: nobody has said what is in it.
    assert _loaded(session, STARTED_AT) == {
        (SlotKind.FEEDER, 3): None,
        (SlotKind.EXTERNAL, None): white,
        (SlotKind.UNKNOWN, None): black,
    }

    with pytest.raises(InvalidInputError):
        _load(session, None, None, kind=SlotKind.UNKNOWN)
    with pytest.raises(InvalidInputError):
        _load(session, white, None)


def test_h16_a_swap_told_later_counts_from_when_it_happened(session: Session) -> None:
    black_b = add_spool(session)
    black_c = add_spool(session, "Black C", 176)
    attempt_id = uuid4()
    _load(session, black_b, 1)
    settle(session, attempt_id, [used(black_b, 44)])
    result = _load(session, black_c, 1, STARTED_AT)

    assert _loaded(session, WEIGHED_AT) == {(SlotKind.FEEDER, 1): black_b}
    assert _loaded(session, DURING_PRINT) == {(SlotKind.FEEDER, 1): black_c}
    [review] = result.attempts_to_review
    assert (review.attempt_id, review.charged_spool_id, review.settlement_number) == (
        attempt_id,
        black_b,
        1,
    )
    assert review.grams == 44
    assert spools.attempt_usage(session, attempt_id).settlement_number == 1


def test_a_swap_after_the_print_asks_for_no_review(session: Session) -> None:
    black_b = add_spool(session)
    black_c = add_spool(session, "Black C", 176)
    _load(session, black_b, 1)
    settle(session, uuid4(), [used(black_b, 44)])

    assert _load(session, black_c, 1, AFTER_PRINT).attempts_to_review == ()


def test_h16_a_swap_of_two_slots_told_later_returns_the_prints_of_both(session: Session) -> None:
    black = add_spool(session)
    white = add_spool(session, "White", 584, colour="White")
    black_print, white_print = uuid4(), uuid4()
    _load(session, black, 1)
    _load(session, white, 2)
    settle(session, black_print, [used(black, 44, 1)])
    settle(session, white_print, [used(white, 5, 2)])

    first = _load(session, black, 2, STARTED_AT, move=True)
    second = _load(session, white, 1, STARTED_AT, move=True)
    to_review = [*first.attempts_to_review, *second.attempts_to_review]

    assert len(to_review) == 2
    assert {(item.attempt_id, item.charged_spool_id) for item in to_review} == {
        (black_print, black),
        (white_print, white),
    }


def test_h16_a_move_told_later_returns_the_prints_of_the_old_slot(session: Session) -> None:
    black_b = add_spool(session)
    old_slot, new_slot = uuid4(), uuid4()
    _load(session, black_b, 1)
    settle(session, old_slot, [used(black_b, 44, 1)])
    settle(session, new_slot, [used(black_b, 5, 3)])
    result = _load(session, black_b, 3, STARTED_AT, move=True)

    assert [item.attempt_id for item in result.attempts_to_review] == [old_slot]


def test_h16_a_print_from_after_the_spool_had_left_needs_no_review(session: Session) -> None:
    black_b = add_spool(session)
    black_c = add_spool(session, "Black C", 176)
    _load(session, black_b, 1)
    _load(session, None, 1, STARTED_AT)
    settle(session, uuid4(), [used(black_b, 44)])

    # Only the hours before the print, when Black B was recorded here, turn out to be wrong.
    since = WEIGHED_AT + timedelta(hours=1)

    assert _load(session, black_c, 1, since).attempts_to_review == ()


def test_h16_a_slot_first_recorded_after_the_print_still_returns_it(session: Session) -> None:
    black_b = add_spool(session)
    black_c = add_spool(session, "Black C", 176)
    attempt_id = uuid4()
    _load(session, black_b, 1, AFTER_PRINT)
    settle(session, attempt_id, [used(black_b, 44, 1)])
    result = _load(session, black_c, 1, STARTED_AT)

    assert [item.attempt_id for item in result.attempts_to_review] == [attempt_id]


def test_h16_a_move_from_a_slot_recorded_after_the_print_still_returns_it(
    session: Session,
) -> None:
    black_b = add_spool(session)
    old_slot, new_slot = uuid4(), uuid4()
    _load(session, black_b, 1, AFTER_PRINT)
    settle(session, old_slot, [used(black_b, 44, 1)])
    settle(session, new_slot, [used(black_b, 5, 3)])
    result = _load(session, black_b, 3, STARTED_AT, move=True)

    assert [item.attempt_id for item in result.attempts_to_review] == [old_slot]


def test_h16_a_move_from_an_unknown_slot_returns_the_prints_of_other_channels(
    session: Session,
) -> None:
    black_b = add_spool(session)
    other_slot, new_slot = uuid4(), uuid4()
    _load(session, black_b, None, kind=SlotKind.UNKNOWN)
    settle(session, other_slot, [used(black_b, 44, 1)])
    settle(session, new_slot, [used(black_b, 5, 2)])
    result = _load(session, black_b, 2, STARTED_AT, move=True)

    assert [item.attempt_id for item in result.attempts_to_review] == [other_slot]


def test_backdating_replaces_what_was_recorded_from_then_on(session: Session) -> None:
    black_b = add_spool(session)
    black_c = add_spool(session, "Black C", 176)
    white = add_spool(session, "White", 584, colour="White")
    _load(session, black_b, 1, STARTED_AT)
    _load(session, black_c, 1, ENDED_AT)
    _load(session, white, 1, WEIGHED_AT)

    for moment in (WEIGHED_AT, DURING_PRINT, AFTER_PRINT):
        assert _loaded(session, moment) == {(SlotKind.FEEDER, 1): white}


def test_clearing_a_slot_makes_it_unknown_again(session: Session) -> None:
    white = add_spool(session, "White", 584, colour="White")
    change = SlotChange(PRINTER_ID, SlotKind.FEEDER, 2, None, STARTED_AT)
    _load(session, white, 2)

    assert spools.clear_slot(session, OWNER, change)
    assert not spools.clear_slot(session, OWNER, change)
    assert _loaded(session, STARTED_AT) == {}
    assert _loaded(session, WEIGHED_AT) == {(SlotKind.FEEDER, 2): white}


@pytest.mark.parametrize("same", ["slot", "spool"])
def test_the_database_itself_refuses_overlapping_intervals(session: Session, same: str) -> None:
    white = add_spool(session, "White", 584, colour="White")
    black = add_spool(session)
    _load(session, white, 2)
    session.add(
        SlotInterval(
            printer_id=PRINTER_ID,
            slot_kind=SlotKind.FEEDER,
            channel=2 if same == "slot" else 3,
            spool_id=black if same == "slot" else white,
            loaded_from=WEIGHED_AT + timedelta(minutes=1),
        )
    )

    with pytest.raises(IntegrityError, match="ex_spools_slot_intervals"):
        session.flush()


def test_a_retired_spool_leaves_its_slot_and_cannot_be_loaded(session: Session) -> None:
    white = add_spool(session, "White", 584, colour="White")
    _load(session, white, 2)
    spools.retire_spool(session, OWNER, white)

    assert _loaded(session, spools.get_spool(session, white).retired_at or AFTER_PRINT) == {}

    with pytest.raises(ConflictError) as refused:
        _load(session, white, 2, None)

    assert refused.value.code == "spool_retired"
