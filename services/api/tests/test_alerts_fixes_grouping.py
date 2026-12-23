"""Late deliveries, tiny changes and short returns never bring back what the owner closed."""

from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.alerts import inbox, mutes
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertKind, VisitForecast
from filamentry.alerts.models import Incident
from filamentry.core.errors import InvalidInputError
from tests.test_alerts_support import at, signal

pytestmark = pytest.mark.postgres

CAMERA = AlertCategory.CAMERA_INTERRUPTED


def _forecast(minute: float, needed_minute: float) -> VisitForecast:
    return VisitForecast(
        visit_key="swap-1",
        window_start_at=at(60),
        window_end_at=at(120),
        needed_at=at(needed_minute),
        observed_at=at(minute),
    )


def _only_incident(session: Session) -> Incident:
    return session.scalars(select(Incident)).one()


def test_a_late_forecast_opens_no_second_alert_after_the_owner_closed_it(session: Session) -> None:
    alerts.report_visit(session, _forecast(5, 150))
    inbox.close(session, OWNER, _only_incident(session).id)

    alerts.report_visit(session, _forecast(3, 170))

    assert _only_incident(session).resolved_at is not None
    assert inbox.new_count(session) == 0


def test_a_late_forecast_that_fits_does_not_close_an_alert_about_a_newer_one(
    session: Session,
) -> None:
    alerts.report_visit(session, _forecast(1, 150))
    alerts.report_visit(session, _forecast(5, 150))

    alerts.report_visit(session, _forecast(3, 90))

    assert _only_incident(session).resolved_at is None


def test_a_late_finding_after_the_owner_closed_a_moved_finish_opens_nothing(
    session: Session,
) -> None:
    attempt_id = uuid4()
    alerts.report(session, signal(AlertCategory.FINISH_SHIFTED, 5, attempt_id=attempt_id))
    inbox.close(session, OWNER, _only_incident(session).id)

    late = alerts.report(session, signal(AlertCategory.FINISH_SHIFTED, 3, attempt_id=attempt_id))

    assert not late.new_incident
    assert _only_incident(session).resolved_at is not None


def test_a_forecast_that_moves_seconds_leaves_a_closed_alert_closed(session: Session) -> None:
    alerts.report_visit(session, _forecast(1, 150))
    inbox.close(session, OWNER, _only_incident(session).id)

    for step in range(2, 6):
        alerts.report_visit(session, _forecast(step, 150 + step / 60))

    assert _only_incident(session).resolved_at is not None

    # Small steps add up: they are compared with what the alert shows.
    for step in range(6, 12):
        alerts.report_visit(session, _forecast(step, 150 + 2 * (step - 5)))

    assert _only_incident(session).resolved_at is None


def test_a_short_return_does_not_end_an_outage_the_owner_closed(session: Session) -> None:
    first = alerts.report(session, signal(CAMERA, 0, key="camera:a"))
    inbox.close(session, OWNER, first.incident_id)

    # Back for a few seconds, then lost again: the first one was never seen to end.
    alerts.recovering(session, "camera:a", at(2))
    lost_again = alerts.report(session, signal(CAMERA, 4, key="camera:a"))

    assert not lost_again.new_incident
    assert _only_incident(session).resolved_at is not None

    alerts.resolve(session, "camera:a", at(6))

    assert alerts.report(session, signal(CAMERA, 9, key="camera:a")).new_incident


def test_muting_until_a_print_ends_is_refused_once_its_result_was_noted(session: Session) -> None:
    """Also when no alert ever said that this print ended."""
    attempt_id = uuid4()

    for _ in range(2):
        alerts.handle_print_result(session, OWNER, attempt_id)

    with pytest.raises(InvalidInputError) as refused:
        mutes.set_choice(
            session,
            OWNER,
            AlertKind.CAMERA,
            muted=True,
            until=None,
            attempt_id=attempt_id,
            version=0,
        )

    assert refused.value.code == "print_already_ended"
