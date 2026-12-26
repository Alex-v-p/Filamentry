"""The slot of a used up spool is empty from that moment (D4, "Mark as used up")."""

from datetime import datetime
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.errors import ConflictError
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotChange, SlotContent, SlotKind
from tests.test_activity_sentences_support import the_entry
from tests.test_spools_shelf_support import (
    PRINTER,
    at,
    confirm,
    free,
    from_slot,
    load,
    over,
    running,
    spool,
    tell,
)
from tests.test_spools_support import add_spool, used

pytestmark = pytest.mark.postgres

WENT_IN = at("08:05")
USED_UP = at("18:30")


@pytest.fixture
def black_d(session: Session) -> UUID:
    """A sample spool, so that the clock of the recording says when it is used up."""
    spool_id = add_spool(session, "Black D", 192, sample_code="B-04")
    load(session, spool_id, 1, WENT_IN)

    return spool_id


@pytest.fixture
def black_c(session: Session) -> UUID:
    return spool(session, "Black C", 176)


def _slot(session: Session, channel: int = 1) -> tuple[SlotContent, UUID | None]:
    slot = spools.slot_states(session, PRINTER, [1, 2]).slots[channel - 1]

    return slot.content, slot.spool_id


def _use_up(session: Session, spool_id: UUID, now: datetime = USED_UP) -> UUID:
    spools.retire_spool(session, OWNER, spool_id, demo_now=now)

    return the_entry(session, "spool.retired").id


def _undo(session: Session, event_id: UUID, now: datetime = USED_UP) -> UUID:
    undone = spools.undo(session, OWNER, event_id, demo_now=now).event_id
    assert undone is not None

    return undone


def _newest_slot_change(session: Session) -> UUID:
    [entry], _ = activity.list_events(session, ActivityFilter(actions=("slot.assigned",)), limit=1)

    return entry.id


EMPTY = (SlotContent.EMPTY, None)
UNKNOWN = (SlotContent.UNKNOWN, None)


# At 08:05 the recording stands still, so it leaves at the very moment that it went in.
@pytest.mark.parametrize("used_up", [WENT_IN, USED_UP])
def test_the_slot_is_empty_and_undo_fills_it_every_time(
    session: Session, black_d: UUID, used_up: datetime
) -> None:
    event_id = _use_up(session, black_d, used_up)

    for _ in range(2):
        slot = spools.slot_states(session, PRINTER, [1]).slots[0]
        assert (slot.content, slot.since) == (SlotContent.EMPTY, used_up)

        undone = _undo(session, event_id, used_up)
        assert _slot(session) == (SlotContent.SPOOL, black_d)

        event_id = _undo(session, undone, used_up)


@pytest.mark.parametrize("used_up", [WENT_IN, USED_UP])
@pytest.mark.parametrize("set_to", ["spool", "unknown"])
def test_undo_leaves_what_was_said_about_the_slot_since(
    session: Session, black_d: UUID, black_c: UUID, used_up: datetime, set_to: str
) -> None:
    event_id = _use_up(session, black_d, used_up)

    if set_to == "spool":
        load(session, black_c, 1, used_up)
        expected: tuple[SlotContent, UUID | None] = (SlotContent.SPOOL, black_c)
    else:
        spools.clear_slot(session, OWNER, SlotChange(PRINTER, SlotKind.FEEDER, 1, None, used_up))
        expected = UNKNOWN

    outcome = spools.undo(session, OWNER, event_id, demo_now=used_up)

    assert outcome.back_in_slot == ((black_d, False),)
    assert _slot(session) == expected

    assert outcome.event_id is not None
    _undo(session, outcome.event_id, used_up)
    assert _slot(session) == expected


def test_a_moment_from_before_it_went_in_counts_as_that_moment(
    session: Session, black_d: UUID, black_c: UUID
) -> None:
    """Another device can load the slot just after this one read the clock of the recording."""
    load(session, black_c, 1, at("18:00"))
    load(session, black_d, 1, at("18:10"))
    _use_up(session, black_d, at("18:09"))

    slot = spools.slot_states(session, PRINTER, [1]).slots[0]
    assert (slot.content, slot.since) == (SlotContent.EMPTY, at("18:10"))


def test_use_again_leaves_the_slot_empty(session: Session, black_d: UUID) -> None:
    _use_up(session, black_d)
    spools.restore_spool(session, OWNER, black_d)
    assert _slot(session) == EMPTY

    undone = _undo(session, the_entry(session, "spool.restored").id)
    _undo(session, undone)
    assert _slot(session) == EMPTY


def test_put_back_and_undone_again_returns_to_the_slot_it_was_in_by_then(
    session: Session, black_d: UUID
) -> None:
    undone = _undo(session, _use_up(session, black_d))
    load(session, black_d, 2, at("18:40"), move=True)
    put_back = _undo(session, undone, at("18:50"))
    assert (_slot(session), _slot(session, 2)) == (EMPTY, EMPTY)

    _undo(session, put_back, at("18:50"))
    assert (_slot(session), _slot(session, 2)) == (EMPTY, (SlotContent.SPOOL, black_d))


def test_a_slot_change_can_be_undone_after_an_undo_took_its_spool_out(
    session: Session, black_d: UUID, black_c: UUID
) -> None:
    _use_up(session, black_d)
    spools.restore_spool(session, OWNER, black_d)
    load(session, black_c, 1, at("18:35"))
    load(session, black_d, 1, at("18:40"))
    swap = _newest_slot_change(session)
    _undo(session, the_entry(session, "spool.restored").id, at("18:50"))
    assert _slot(session) == EMPTY

    undone = _undo(session, swap)
    assert _slot(session) == (SlotContent.SPOOL, black_c)

    _undo(session, undone)
    assert _slot(session) == EMPTY


def test_deleted_for_good_leaves_the_slot_empty(session: Session, black_d: UUID) -> None:
    event_id = _use_up(session, black_d)
    spools.delete_spool(session, OWNER, black_d)
    assert _slot(session) == EMPTY

    with pytest.raises(ConflictError):
        _undo(session, event_id)


def test_a_print_from_the_slot_keeps_the_spool_from_being_used_up(
    session: Session, black_c: UUID
) -> None:
    """While it runs or waits for its grams. Confirmed, it stays as it was, with no open line."""
    black_a = spool(session, "Black A", 192)
    load(session, black_a, 1, WENT_IN)
    report = running(from_slot(1), label="Clip")
    tell(session, report)

    with pytest.raises(ConflictError), session.begin_nested():
        spools.retire_spool(session, OWNER, black_a)

    assert _slot(session) == (SlotContent.SPOOL, black_a)

    done = over(report)
    tell(session, done)
    confirm(session, done, used(black_a, 10))
    spools.retire_spool(session, OWNER, black_a)

    assert _slot(session) == EMPTY
    lines = spools.spools_of_print(session, report.attempt_id)
    assert [line.spool_id for line in lines] == [black_a]
    assert free(session, black_c).new_plates_g == 176
