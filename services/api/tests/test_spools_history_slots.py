"""What the history says about slots: the slot, what was in it and what is in it now (D9)."""

from datetime import datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEntry, ActivityFilter, UndoAvailability
from filamentry.activity.sentences import moment
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotChange, SlotKind
from tests.test_activity_sentences_support import check_entry
from tests.test_spools_support import ENDED_AT, STARTED_AT, WEIGHED_AT, add_spool

pytestmark = pytest.mark.postgres

PRINTER_ID = uuid4()


@pytest.fixture
def black(session: Session) -> UUID:
    return add_spool(session)


@pytest.fixture
def white(session: Session) -> UUID:
    return add_spool(session, "White", 584, colour="White")


def _put(
    session: Session,
    spool_id: UUID | None,
    channel: int | None = 2,
    kind: SlotKind = SlotKind.FEEDER,
    since: datetime | None = None,
    *,
    move: bool = False,
) -> None:
    spools.assign_slot(session, OWNER, SlotChange(PRINTER_ID, kind, channel, spool_id, since, move))


def _entries(session: Session) -> list[ActivityEntry]:
    """Newest first."""
    actions = ("slot.assigned", "slot.cleared")
    entries, _ = activity.list_events(session, ActivityFilter(actions=actions), limit=20)

    return entries


def test_a_first_spool_goes_into_a_slot_that_was_unknown(session: Session, white: UUID) -> None:
    _put(session, white)
    _put(session, white)
    [entry] = _entries(session)

    check_entry(
        entry,
        reads="Put [White W-01] in slot 2",
        under="Slot 2: unknown to [White W-01].",
        linked={white, PRINTER_ID},
        own={white: ("You put it in slot 2", "")},
    )


def test_a_swap_is_found_from_both_spools(session: Session, black: UUID, white: UUID) -> None:
    _put(session, black)
    _put(session, white)
    entry = _entries(session)[0]

    check_entry(
        entry,
        reads="Put [White W-01] in slot 2",
        under="Slot 2: [Black B B-01] to [White W-01].",
        linked={black, white},
        own={
            white: ("You put it in slot 2", ""),
            black: ("You took it out of slot 2", ""),
        },
    )

    for spool_id in (black, white):
        found, _ = activity.list_events(
            session, ActivityFilter(item_ids=(spool_id,), actions=("slot.assigned",)), limit=5
        )
        assert entry.id in {one.id for one in found}


def test_empty_and_unknown_are_told_apart(session: Session, white: UUID) -> None:
    _put(session, white)
    _put(session, None)
    spools.clear_slot(session, OWNER, SlotChange(PRINTER_ID, SlotKind.FEEDER, 2, None))
    _put(session, white)
    spools.clear_slot(session, OWNER, SlotChange(PRINTER_ID, SlotKind.FEEDER, 2, None))
    spool_unknown, _, slot_unknown, emptied, _ = _entries(session)

    check_entry(
        emptied,
        reads="Took [White W-01] out of slot 2",
        under="Slot 2: [White W-01] to empty.",
        own={white: ("You took it out of slot 2", "")},
    )
    check_entry(slot_unknown, reads="Set slot 2 to unknown", under="Slot 2: empty to unknown.")
    check_entry(
        spool_unknown,
        reads="Set slot 2 to unknown",
        under="Slot 2: [White W-01] to unknown.",
        linked={white},
        own={white: ("You set slot 2 to unknown", "")},
    )


def test_a_move_says_where_the_spool_came_from(session: Session, white: UUID) -> None:
    _put(session, white, None, SlotKind.EXTERNAL)
    _put(session, white, 1, move=True)
    moved, on_holder = _entries(session)

    check_entry(
        on_holder,
        reads="Put [White W-01] on the spool holder",
        under="Spool holder: unknown to [White W-01].",
        own={white: ("You put it on the spool holder", "")},
    )
    check_entry(
        moved,
        reads="Put [White W-01] in slot 1",
        under="Slot 1: unknown to [White W-01]. Spool holder: [White W-01] to unknown.",
        own={white: ("You put it in slot 1", "")},
    )


def test_an_unknown_slot(session: Session, white: UUID) -> None:
    _put(session, white, None, SlotKind.UNKNOWN)
    spools.clear_slot(session, OWNER, SlotChange(PRINTER_ID, SlotKind.UNKNOWN, None, white))
    taken_out, put_in = _entries(session)

    check_entry(
        put_in,
        reads="Put [White W-01] in an unknown slot",
        own={white: ("You put it in an unknown slot", "")},
    )
    check_entry(
        taken_out,
        reads="Took [White W-01] out of an unknown slot",
        own={white: ("You took it out of an unknown slot", "")},
    )


def test_another_start_of_the_same_spool(session: Session, white: UUID) -> None:
    _put(session, white, since=STARTED_AT)
    _put(session, white, since=WEIGHED_AT)

    check_entry(
        _entries(session)[0],
        reads="Changed since when [White W-01] is in slot 2",
        under=f"{moment(STARTED_AT)} to {moment(WEIGHED_AT)}.",
        own={white: ("You changed since when it is in slot 2", "")},
    )


def test_a_later_change_of_the_slot_or_the_spool_ends_the_undo(
    session: Session, black: UUID, white: UUID
) -> None:
    _put(session, white, 2)
    [entry] = _entries(session)
    _put(session, black, 1)
    assert activity.get_event(session, entry.id).undo.availability is UndoAvailability.POSSIBLE

    spools.retire_spool(session, OWNER, white)
    assert activity.get_event(session, entry.id).undo.reason == "changed_since"


def test_used_up_names_the_slot_it_left(session: Session, white: UUID) -> None:
    _put(session, white)
    spools.retire_spool(session, OWNER, white)
    [entry], _ = activity.list_events(session, ActivityFilter(actions=("spool.retired",)), limit=5)

    assert entry.summary == "Marked White W-01 as used up\n584 g left. Taken out of slot 2."


def test_a_spool_replaced_only_in_the_past_keeps_the_undo_of_where_it_is_now(
    session: Session, black: UUID, white: UUID
) -> None:
    _put(session, black, 2, since=STARTED_AT)
    _put(session, None, 2, since=ENDED_AT)
    _put(session, black, 1, since=ENDED_AT)
    in_slot_1 = _entries(session)[0]
    _put(session, white, 2, since=WEIGHED_AT)
    replaced = _entries(session)[0]

    assert black in {item.id for item in replaced.items}
    state = activity.get_event(session, in_slot_1.id).undo
    assert state.availability is UndoAvailability.POSSIBLE
