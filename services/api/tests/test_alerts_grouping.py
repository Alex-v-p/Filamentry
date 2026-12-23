"""What makes two findings the same alert (H50, I135, H53)."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.alerts import inbox, mutes
from filamentry.alerts import service as alerts
from filamentry.alerts.config import get_alert_settings
from filamentry.alerts.contracts import AlertCategory, AlertKind, VisitForecast
from filamentry.alerts.models import Incident, Period
from tests.test_alerts_support import at, close_by_owner, running_print, signal

pytestmark = pytest.mark.postgres

CAMERA = AlertCategory.CAMERA_INTERRUPTED
FAR_FUTURE = datetime(2100, 1, 1, tzinfo=UTC)


def _periods(session: Session) -> int:
    return session.scalar(select(func.count(Period.id))) or 0


def _incident(session: Session, incident_id: object) -> Incident:
    return session.get_one(Incident, incident_id)


def test_an_outage_that_returns_soon_reopens_the_alert_and_makes_it_new(session: Session) -> None:
    first = alerts.report(session, signal(CAMERA, 0, key="camera:a"))
    alerts.resolve(session, "camera:a", at(2))
    inbox.mark_all_seen(session, OWNER, as_of=FAR_FUTURE)

    again = alerts.report(session, signal(CAMERA, 12, key="camera:a"))
    incident = _incident(session, first.incident_id)

    assert again.incident_id == first.incident_id and not again.new_incident
    assert incident.resolved_at is None and incident.handled_at is None
    assert _periods(session) == 2


def test_an_outage_after_the_window_is_a_new_alert(session: Session) -> None:
    first = alerts.report(session, signal(CAMERA, 0, key="camera:a"))
    alerts.resolve(session, "camera:a", at(2))

    later = alerts.report(session, signal(CAMERA, 12.5, key="camera:a"))

    assert later.new_incident and later.incident_id != first.incident_id


def test_the_window_is_a_setting(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_ALERTS_REOPEN_S", "30")
    get_alert_settings.cache_clear()
    alerts.report(session, signal(CAMERA, 0, key="camera:a"))
    alerts.resolve(session, "camera:a", at(2))

    later = alerts.report(session, signal(CAMERA, 3, key="camera:a"))
    get_alert_settings.cache_clear()

    assert later.new_incident


def test_old_findings_delivered_again_reopen_nothing(session: Session) -> None:
    first = alerts.report(session, signal(CAMERA, 0, key="camera:a"))
    alerts.resolve(session, "camera:a", at(2))

    repeated = alerts.report(session, signal(CAMERA, 0, key="camera:a"))
    # Not seen before, but made while the problem was still there.
    late = alerts.report(session, signal(CAMERA, 1, key="camera:a"))

    assert not repeated.new_finding
    assert late.incident_id == first.incident_id and not late.new_incident
    assert _incident(session, first.incident_id).resolved_at == at(2)
    assert _periods(session) == 1


def test_lost_again_before_closing_is_a_second_period(session: Session) -> None:
    first = alerts.report(session, signal(CAMERA, 0, key="camera:a"))
    alerts.recovering(session, "camera:a", at(1))
    alerts.report(session, signal(CAMERA, 3, key="camera:a"))

    assert _periods(session) == 2
    assert _incident(session, first.incident_id).started_at == at(3)


def test_a_dismissed_problem_stays_quiet_for_that_print(session: Session) -> None:
    attempt_id = uuid4()
    finding = signal(AlertCategory.VISUAL_FAILURE, 0, attempt_id=attempt_id)
    first = alerts.report(session, finding)
    inbox.answer(session, OWNER, first.incident_id, value=inbox.DISMISSED)

    seen_again = alerts.report(
        session, signal(AlertCategory.VISUAL_FAILURE, 30, attempt_id=attempt_id)
    )
    incident = _incident(session, first.incident_id)

    assert seen_again.incident_id == first.incident_id and not seen_again.new_incident
    assert incident.resolved_at is not None and incident.handled_at is not None


def test_a_cancelled_print_is_quiet_and_an_unknown_end_is_not(session: Session) -> None:
    cancelled = alerts.report(session, signal(AlertCategory.PRINT_CANCELLED, 0, attempt_id=uuid4()))
    unknown = alerts.report(
        session, signal(AlertCategory.PRINT_ENDED_UNKNOWN, 0, attempt_id=uuid4())
    )

    assert _incident(session, cancelled.incident_id).handled_at is not None
    assert _incident(session, unknown.incident_id).handled_at is None
    assert inbox.new_count(session) == 1


def test_noting_a_result_handles_the_end_of_the_print_but_not_the_camera(
    session: Session,
) -> None:
    attempt_id = uuid4()
    failed = alerts.report(session, signal(AlertCategory.PRINTER_FAILURE, 0, attempt_id=attempt_id))
    strands = alerts.report(session, signal(AlertCategory.VISUAL_FAILURE, 0, attempt_id=attempt_id))

    alerts.handle_print_result(session, OWNER, attempt_id)

    assert _incident(session, failed.incident_id).handled_at is not None
    assert _incident(session, strands.incident_id).handled_at is None


def _forecast(minute: float, needed_minute: float) -> VisitForecast:
    return VisitForecast(
        visit_key="swap-1",
        window_start_at=at(60),
        window_end_at=at(120),
        needed_at=at(needed_minute),
        observed_at=at(minute),
    )


def test_a_visit_moving_out_of_its_window_is_one_alert(session: Session) -> None:
    alerts.report_visit(session, _forecast(0, 90))
    assert inbox.new_count(session) == 0

    alerts.report_visit(session, _forecast(1, 150))
    alerts.report_visit(session, _forecast(2, 150))
    alerts.report_visit(session, _forecast(3, 100))
    alerts.report_visit(session, _forecast(50, 160))

    (incident,) = session.scalars(select(Incident)).all()
    assert incident.category == AlertCategory.VISIT_MOVED
    assert incident.resolved_at is None and incident.handled_at is None
    assert _periods(session) == 2


def test_a_closed_visit_alert_stays_closed_until_the_forecast_changes(session: Session) -> None:
    alerts.report_visit(session, _forecast(1, 150))
    (incident,) = session.scalars(select(Incident)).all()
    close_by_owner(session, incident.id)

    alerts.report_visit(session, _forecast(2, 150))
    alerts.report_visit(session, _forecast(3, 150))

    assert incident.resolved_at is not None and inbox.new_count(session) == 0

    alerts.report_visit(session, _forecast(4, 170))

    assert session.scalars(select(Incident)).all() == [incident]
    assert incident.resolved_at is None and incident.handled_at is None
    assert _periods(session) == 1


def test_a_finish_that_moves_again_reopens_the_closed_alert(session: Session) -> None:
    attempt_id = uuid4()
    shifted = AlertCategory.FINISH_SHIFTED
    first = alerts.report(session, signal(shifted, 0, attempt_id=attempt_id))
    close_by_owner(session, first.incident_id)

    again = alerts.report(session, signal(shifted, 5, attempt_id=attempt_id))

    assert again.incident_id == first.incident_id and not again.new_incident
    assert _incident(session, first.incident_id).resolved_at is None


def test_an_outage_after_one_the_owner_closed_is_a_new_alert(session: Session) -> None:
    first = alerts.report(session, signal(CAMERA, 0, key="camera:a"))
    close_by_owner(session, first.incident_id)
    alerts.resolve(session, "camera:a", at(2))

    later = alerts.report(session, signal(CAMERA, 3, key="camera:a"))

    assert later.new_incident


def test_noting_a_result_ends_a_mute_that_waited_for_the_print(session: Session) -> None:
    attempt_id = running_print(session)
    mutes.set_choice(
        session,
        OWNER,
        AlertKind.CAMERA,
        muted=True,
        until=None,
        attempt_id=attempt_id,
        version=0,
    )

    alerts.handle_print_result(session, OWNER, attempt_id)

    assert mutes.muted_kinds(session) == set()
