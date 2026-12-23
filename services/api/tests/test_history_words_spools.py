"""Spool entries whose rules changed with the final words of D9."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    OWNER,
    ActivityEntry,
    ActivityFilter,
    LinkedItem,
    UndoAvailability,
)
from filamentry.activity.models import ActivityRecord
from filamentry.activity.sentences import moment
from filamentry.core.errors import InvalidInputError
from filamentry.spools import service as spools
from filamentry.spools.administration import SpoolPreferences
from filamentry.spools.contracts import SlotChange, SlotKind
from tests.test_activity_sentences_support import check_entry, written_out
from tests.test_spools_support import add_spool, settle, used

pytestmark = pytest.mark.postgres

PRINTER_ID = uuid4()


@pytest.fixture
def white(session: Session) -> UUID:
    return add_spool(session, "White", 584, colour="White")


def test_the_low_stock_limit_writes_no_entry(session: Session) -> None:
    preferences = spools.get_preferences(session)
    count = select(func.count()).select_from(ActivityRecord)
    before = session.scalar(count)

    spools.update_preferences(
        session, OWNER, SpoolPreferences(low_stock_g=None, version=preferences.version)
    )

    assert spools.get_preferences(session).low_stock_g is None
    assert session.scalar(count) == before


@pytest.mark.parametrize("is_empty", [False, True], ids=["spool", "empty slot"])
def test_another_start_time_links_the_print_that_moves_with_it(
    session: Session, white: UUID, is_empty: bool
) -> None:
    now = datetime.now(UTC)
    recorded, earlier = now - timedelta(hours=1), now - timedelta(hours=3)
    spool_id = None if is_empty else white
    moved = LinkedItem("attempt", uuid4(), "Two-tone label")
    spools.assign_slot(
        session, OWNER, SlotChange(PRINTER_ID, SlotKind.FEEDER, 2, spool_id, recorded)
    )

    spools.assign_slot(
        session,
        OWNER,
        SlotChange(PRINTER_ID, SlotKind.FEEDER, 2, spool_id, earlier, moves_print=moved),
    )

    entry = _entry_about(session, moved.id)
    under = f"{moment(recorded)} to {moment(earlier)}."

    if is_empty:
        check_entry(
            entry, reads="Changed since when slot 2 is empty", under=under, linked={moved.id}
        )
    else:
        check_entry(
            entry,
            reads="Changed since when [White W-01] is in slot 2",
            under=under,
            linked={white, moved.id},
            own={white: ("You changed since when it is in slot 2", "")},
        )

    assert entry.facts["moved_attempt_id"] == str(moved.id)
    assert entry.undo.availability is UndoAvailability.POSSIBLE

    # The owner corrects what that print used, so taking the move back would undo too much.
    settle(session, moved.id, [used(white, 10)])

    assert _entry_about(session, moved.id, entry.id).undo.availability is (
        UndoAvailability.IMPOSSIBLE
    )


@pytest.mark.parametrize("is_clearing", [False, True], ids=["another spool", "cleared"])
def test_a_print_cannot_move_with_any_other_slot_change(
    session: Session, white: UUID, is_clearing: bool
) -> None:
    moved = LinkedItem("attempt", uuid4(), "Two-tone label")
    spools.assign_slot(session, OWNER, SlotChange(PRINTER_ID, SlotKind.FEEDER, 2, white))
    change = SlotChange(PRINTER_ID, SlotKind.FEEDER, 2, None, moves_print=moved)
    before = session.scalar(select(func.count()).select_from(ActivityRecord))
    write = spools.clear_slot if is_clearing else spools.assign_slot

    with pytest.raises(InvalidInputError):
        write(session, OWNER, change)

    assert session.scalar(select(func.count()).select_from(ActivityRecord)) == before


def test_the_undo_stays_when_the_print_was_moved_first(session: Session, white: UUID) -> None:
    now = datetime.now(UTC)
    moved = LinkedItem("attempt", uuid4(), "Two-tone label")
    recorded = SlotChange(PRINTER_ID, SlotKind.FEEDER, 2, white, now - timedelta(hours=1))
    spools.assign_slot(session, OWNER, recorded)

    settle(session, moved.id, [used(white, 10)])
    earlier = replace(recorded, since=now - timedelta(hours=3), moves_print=moved)
    spools.assign_slot(session, OWNER, earlier)

    entry = _entry_about(session, moved.id)
    assert entry.action == "slot.assigned"
    assert entry.undo.availability is UndoAvailability.POSSIBLE


def test_other_content_in_a_slot_links_the_running_print(session: Session, white: UUID) -> None:
    running = LinkedItem("attempt", uuid4(), "Two-tone label")
    slot = SlotChange(PRINTER_ID, SlotKind.FEEDER, 2, white, running_print=running)
    now = datetime.now(UTC)

    spools.assign_slot(session, OWNER, replace(slot, since=now - timedelta(hours=1)))
    spools.assign_slot(session, OWNER, replace(slot, since=now - timedelta(hours=2)))
    spools.assign_slot(session, OWNER, replace(slot, spool_id=None))
    spools.clear_slot(session, OWNER, replace(slot, spool_id=None))

    entries, _ = activity.list_events(session, ActivityFilter(item_ids=(running.id,)), limit=10)
    # The other start time for the same spool is not about the running print.
    assert [written_out(entry.sentence) for entry in entries] == [
        "Set slot 2 to unknown",
        "Took [White W-01] out of slot 2",
        "Put [White W-01] in slot 2",
    ]


def _entry_about(session: Session, item_id: UUID, entry_id: UUID | None = None) -> ActivityEntry:
    """The newest entry about the item, or the one with ``entry_id``."""
    entries, _ = activity.list_events(session, ActivityFilter(item_ids=(item_id,)), limit=10)

    return next(entry for entry in entries if entry_id in (None, entry.id))
