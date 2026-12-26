"""The slot that a spool leaves by a move is empty from that moment (D4, "Slots", criterion 11)."""

from datetime import datetime
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.errors import InvalidInputError
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotChange, SlotContent, SlotKind, SlotState
from tests.test_spools_shelf_support import (
    PRINTER,
    WEIGHED_DURING,
    at,
    confirm,
    free,
    from_slot,
    load,
    name_now,
    over,
    running,
    spool,
    tell,
    weigh_scale,
)
from tests.test_spools_support import used

pytestmark = pytest.mark.postgres

MOVED = at("18:10")
NAMED = at("18:15")


@pytest.fixture
def black_a(session: Session) -> UUID:
    """In slot 1 since 08:05."""
    spool_id = spool(session, "Black A", 192)
    load(session, spool_id, 1, at("08:05"))

    return spool_id


@pytest.fixture
def black_b(session: Session) -> UUID:
    return spool(session, "Black B", 158)


def _slot(session: Session, channel: int) -> SlotState:
    return spools.slot_states(session, PRINTER, [1, 2, 3, 4]).slots[channel - 1]


def _shown(session: Session, channel: int) -> tuple[SlotContent, datetime | None]:
    slot = _slot(session, channel)

    return slot.content, slot.since


def _in_slot_1(session: Session) -> list[tuple[UUID | None, datetime, datetime | None]]:
    """Everything that was in it. A time that is missing here was unknown."""
    return [
        (row.spool_id, row.loaded_from, row.loaded_until)
        for row in spools.slots_during(session, PRINTER, at("08:00"), None)
        if row.channel == 1
    ]


def _undo_newest(session: Session) -> UUID:
    """Returns the entry that puts it back."""
    [entry], _ = activity.list_events(session, ActivityFilter(actions=("slot.assigned",)), limit=1)
    undone = spools.undo(session, OWNER, entry.id)
    assert undone.event_id is not None

    return undone.event_id


def _amount(session: Session, spool_id: UUID) -> tuple[object, bool]:
    now = free(session, spool_id)

    return now.net_g, now.is_upper_bound


# --- The slots ------------------------------------------------------------------------------------


# At 08:05 the spool leaves at the very moment that it went in, as on a recording that has ended.
@pytest.mark.parametrize("moved_at", [at("08:05"), MOVED])
def test_a_move_empties_the_slot_and_its_undo_fills_it_again(
    session: Session, black_a: UUID, moved_at: datetime
) -> None:
    load(session, black_a, 4, moved_at, move=True)

    assert _shown(session, 1) == (SlotContent.EMPTY, moved_at)
    assert _shown(session, 4) == (SlotContent.SPOOL, moved_at)

    put_back = _undo_newest(session)
    assert _shown(session, 1) == (SlotContent.SPOOL, at("08:05"))
    assert _shown(session, 4) == (SlotContent.UNKNOWN, None)

    spools.undo(session, OWNER, put_back)
    assert _shown(session, 1) == (SlotContent.EMPTY, moved_at)
    assert _shown(session, 4) == (SlotContent.SPOOL, moved_at)


def test_a_spool_can_move_there_and_back_at_one_moment(session: Session, black_a: UUID) -> None:
    load(session, black_a, 4, MOVED, move=True)
    load(session, black_a, 1, MOVED, move=True)

    assert _shown(session, 1) == (SlotContent.SPOOL, MOVED)
    assert _shown(session, 4) == (SlotContent.EMPTY, MOVED)


def test_a_move_to_the_holder_empties_the_slot_and_back(session: Session, black_a: UUID) -> None:
    def move(kind: SlotKind, channel: int | None, since: datetime) -> None:
        change = SlotChange(PRINTER, kind, channel, black_a, since, move=True)
        spools.assign_slot(session, OWNER, change)

    move(SlotKind.EXTERNAL, None, MOVED)
    assert _shown(session, 1) == (SlotContent.EMPTY, MOVED)

    move(SlotKind.FEEDER, 1, NAMED)
    assert spools.slot_states(session, PRINTER, [1]).holder.content is SlotContent.EMPTY


def test_the_slot_is_empty_from_the_corrected_time_of_the_move(
    session: Session, black_a: UUID
) -> None:
    load(session, black_a, 4, MOVED, move=True)

    # Later, and then back to an earlier time.
    for corrected in (at("18:20"), NAMED):
        load(session, black_a, 4, corrected)
        assert _shown(session, 1) == (SlotContent.EMPTY, corrected)

        # It was still in slot 1 until then.
        assert _in_slot_1(session) == [(black_a, at("08:05"), corrected), (None, corrected, None)]

    put_back = _undo_newest(session)
    assert _in_slot_1(session) == [
        (black_a, at("08:05"), at("18:20")),
        (None, at("18:20"), None),
    ]

    spools.undo(session, OWNER, put_back)
    assert _in_slot_1(session) == [(black_a, at("08:05"), NAMED), (None, NAMED, None)]


def test_a_move_can_turn_out_to_be_earlier_but_not_from_before_it_was_there(
    session: Session, black_a: UUID
) -> None:
    load(session, black_a, 4, MOVED, move=True)
    load(session, black_a, 4, at("18:05"))

    assert _in_slot_1(session) == [(black_a, at("08:05"), at("18:05")), (None, at("18:05"), None)]
    assert _shown(session, 4) == (SlotContent.SPOOL, at("18:05"))

    with pytest.raises(InvalidInputError) as refused:
        load(session, black_a, 4, at("08:00"))

    assert refused.value.code == "before_last_change"

    _undo_newest(session)
    assert _in_slot_1(session) == [(black_a, at("08:05"), MOVED), (None, MOVED, None)]


def test_a_move_at_the_moment_it_went_in_can_turn_out_to_be_later(
    session: Session, black_a: UUID
) -> None:
    went_in = at("08:05")
    load(session, black_a, 4, went_in, move=True)

    for corrected in (MOVED, at("18:05")):
        load(session, black_a, 4, corrected)
        assert _in_slot_1(session) == [(black_a, went_in, corrected), (None, corrected, None)]

    put_back = _undo_newest(session)
    assert _in_slot_1(session) == [(black_a, went_in, MOVED), (None, MOVED, None)]

    spools.undo(session, OWNER, put_back)
    assert _in_slot_1(session) == [(black_a, went_in, at("18:05")), (None, at("18:05"), None)]


@pytest.mark.parametrize("corrected", [NAMED, at("18:30")], ids=["before_it", "after_it"])
def test_a_corrected_move_leaves_what_went_in_the_slot_since(
    session: Session, black_a: UUID, black_b: UUID, corrected: datetime
) -> None:
    load(session, black_a, 4, MOVED, move=True)
    load(session, black_b, 1, at("18:20"))
    load(session, black_a, 4, corrected)

    assert (_slot(session, 1).spool_id, _slot(session, 4).spool_id) == (black_b, black_a)

    _undo_newest(session)
    assert _in_slot_1(session) == [
        (black_a, at("08:05"), MOVED),
        (None, MOVED, at("18:20")),
        (black_b, at("18:20"), None),
    ]


def test_the_slot_is_empty_until_its_next_change(
    session: Session, black_a: UUID, black_b: UUID
) -> None:
    load(session, black_a, 4, at("09:00"), move=True)
    load(session, black_b, 1, at("10:00"))
    load(session, black_a, 4, at("12:00"))

    assert _in_slot_1(session) == [
        (black_a, at("08:05"), at("10:00")),
        (black_b, at("10:00"), None),
    ]
    assert _shown(session, 4) == (SlotContent.SPOOL, at("12:00"))


def test_a_move_at_an_unknown_time_leaves_the_slot_empty_since_unknown(
    session: Session, black_a: UUID
) -> None:
    change = SlotChange(
        PRINTER, SlotKind.FEEDER, 4, black_a, move=True, since_unknown=True, now=MOVED
    )
    spools.assign_slot(session, OWNER, change)

    assert _shown(session, 1) == (SlotContent.EMPTY, MOVED)
    assert _slot(session, 1).since_unknown

    # The time is known after all.
    load(session, black_a, 4, NAMED)

    assert _shown(session, 1) == (SlotContent.EMPTY, NAMED)
    assert not _slot(session, 1).since_unknown


# At 08:05 the spool moved at the very moment that it went in.
@pytest.mark.parametrize("moved_at", [at("08:05"), MOVED])
@pytest.mark.parametrize("too_late", [at("18:20"), at("18:30")])
def test_a_move_corrected_past_the_next_change_can_be_corrected_back(
    session: Session, black_a: UUID, black_b: UUID, moved_at: datetime, too_late: datetime
) -> None:
    load(session, black_a, 4, moved_at, move=True)
    load(session, black_b, 1, at("18:20"))
    past_it = [(black_a, at("08:05"), at("18:20")), (black_b, at("18:20"), None)]
    before_it = [
        (black_a, at("08:05"), NAMED),
        (None, NAMED, at("18:20")),
        (black_b, at("18:20"), None),
    ]

    load(session, black_a, 4, too_late)
    assert _in_slot_1(session) == past_it

    load(session, black_a, 4, NAMED)
    assert _in_slot_1(session) == before_it
    assert _shown(session, 4) == (SlotContent.SPOOL, NAMED)

    put_back = _undo_newest(session)
    assert _in_slot_1(session) == past_it

    spools.undo(session, OWNER, put_back)
    assert _in_slot_1(session) == before_it


def test_a_corrected_move_asks_nothing_about_prints_on_the_same_spool(
    session: Session, black_a: UUID
) -> None:
    """Their grams would only move from Black A to Black A."""
    report = running(from_slot(1), label="Clip")
    done = over(report)
    load(session, black_a, 4, at("18:40"), move=True)
    tell(session, done)
    confirm(session, done, used(black_a, 9, 1))

    assert load(session, black_a, 4, at("17:50")).attempts_to_review == ()


# --- Unknown --------------------------------------------------------------------------------------


def test_set_to_unknown_has_a_time_and_never_set_has_none(session: Session, black_a: UUID) -> None:
    spools.clear_slot(session, OWNER, SlotChange(PRINTER, SlotKind.FEEDER, 1, None, MOVED))

    assert _shown(session, 1) == (SlotContent.UNKNOWN, MOVED)
    assert _shown(session, 2) == (SlotContent.UNKNOWN, None)


# --- A print that runs then -----------------------------------------------------------------------


@pytest.mark.parametrize("corrected", [None, at("18:05"), at("18:20")])
def test_a_print_from_the_slot_that_was_left_has_no_unknown_spool(
    session: Session, black_a: UUID, black_b: UUID, corrected: datetime | None
) -> None:
    """The slot is empty, so no other spool on the shelf can be in it."""
    report = running(from_slot(1), label="Clip")
    tell(session, report)
    load(session, black_a, 4, MOVED, move=True)

    if corrected is not None:
        load(session, black_a, 4, corrected)

    lines = spools.spools_of_print(session, report.attempt_id)
    assert [line.spool_id for line in lines] == [black_a]
    assert free(session, black_b).new_plates_g == 158


def test_the_next_spool_in_the_slot_that_was_left_was_weighed_before_it_joined(
    session: Session, black_a: UUID, black_b: UUID
) -> None:
    """It can't have been there before it was named, because the slot was known to be empty."""
    report = running(from_slot(1), label="Clip")
    tell(session, report)
    load(session, black_a, 4, MOVED, move=True)
    weigh_scale(session, black_b, 340, WEIGHED_DURING)
    name_now(session, black_b, 1, NAMED)
    assert _amount(session, black_b) == (140, False)

    done = over(report)
    tell(session, done)
    confirm(session, done, used(black_a, 10), used(black_b, 20))
    assert _amount(session, black_b) == (120, False)
