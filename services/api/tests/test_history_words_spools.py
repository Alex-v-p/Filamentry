"""Spool entries whose rules changed with the final words of D9."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter, LinkedItem
from filamentry.activity.models import ActivityRecord
from filamentry.spools import service as spools
from filamentry.spools.administration import SpoolPreferences
from filamentry.spools.contracts import SlotChange, SlotKind
from tests.test_spools_support import add_spool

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


def test_another_start_time_links_the_print_that_moves_with_it(
    session: Session, white: UUID
) -> None:
    earlier = datetime.now(UTC) - timedelta(hours=3)
    moved = LinkedItem("attempt", uuid4(), "Two-tone label")
    change = SlotChange(PRINTER_ID, SlotKind.FEEDER, 2, white)
    spools.assign_slot(session, OWNER, change)

    spools.assign_slot(
        session,
        OWNER,
        SlotChange(PRINTER_ID, SlotKind.FEEDER, 2, white, earlier, moves_print=moved),
    )

    entries, _ = activity.list_events(session, ActivityFilter(item_ids=(moved.id,)), limit=5)
    [entry] = entries
    assert {white, moved.id} <= {item.id for item in entry.items}
    assert entry.facts["moved_attempt_id"] == str(moved.id)
