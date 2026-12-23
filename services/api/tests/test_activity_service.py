import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEvent

pytestmark = pytest.mark.postgres


def test_an_event_without_ai_data_stores_no_json_null(session: Session) -> None:
    activity.record(
        session,
        ActivityEvent(OWNER, "spool.weighed", "spool", None, "Weighed Black B"),
    )

    assert session.scalar(text("SELECT count(*) FROM activity_events WHERE ai IS NOT NULL")) == 0
