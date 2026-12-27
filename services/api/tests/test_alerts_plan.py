"""Alerts about the plan: one per spool, reminder, left-out plate and print (D7, "Kinds")."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER, LinkedItem
from filamentry.alerts import inbox
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import SpoolSubject, VisitForecast
from filamentry.alerts.models import Incident
from tests.test_alerts_support import at

pytestmark = pytest.mark.postgres

FAR_FUTURE = datetime.fromisoformat("2100-01-01T00:00:00+00:00")
WHITE = SpoolSubject(spool_id=uuid4(), name="White", code="W-02")
PLATE_09 = LinkedItem("plate", uuid4(), "plate 09")
PLATE_10 = LinkedItem("plate", uuid4(), "plate 10")


def _incidents(session: Session) -> list[Incident]:
    return list(session.scalars(select(Incident).order_by(Incident.id)))


def _only(session: Session) -> Incident:
    [incident] = _incidents(session)

    return incident


def _see_all(session: Session) -> None:
    inbox.mark_all_seen(session, OWNER, as_of=FAR_FUTURE)


def _short(session: Session, grams: str, minute: float, *plates: LinkedItem) -> None:
    alerts.report_short_spool(session, WHITE, Decimal(grams), plates or (PLATE_09,), at(minute))


def test_a_short_spool_is_one_alert_with_its_code(session: Session) -> None:
    for minute in (0, 1):
        _short(session, "16", minute)

    incident = _only(session)
    assert incident.title == "White W-02 is 16 g short"
    assert incident.detail == "Plate 09 doesn't fit any more."
    assert incident.spool_id == WHITE.spool_id
    assert incident.handled_at is None


def test_more_grams_short_is_no_news_and_another_plate_is(session: Session) -> None:
    _short(session, "16", 0)
    _see_all(session)

    _short(session, "60", 1)
    assert _only(session).title == "White W-02 is 60 g short"
    assert inbox.new_count(session) == 0

    _short(session, "95.5", 2, PLATE_09, PLATE_10)
    assert _only(session).detail == "Plate 09 and plate 10 don't fit any more."
    assert _only(session).title == "White W-02 is 95.5 g short"
    assert inbox.new_count(session) == 1


def test_short_again_after_it_fitted_is_a_new_alert(session: Session) -> None:
    _short(session, "16", 0)
    alerts.spool_fits_again(session, WHITE.spool_id, at(5))
    # Worked out before the weighing, delivered after it.
    _short(session, "16", 4)

    first = _only(session)
    assert first.title == "White W-02 has enough again"
    assert first.resolved_at == at(5)

    _short(session, "16", 10)

    assert len(_incidents(session)) == 2


def test_a_reminder_gives_one_alert_and_goes_when_the_spool_is_weighed(session: Session) -> None:
    reminder_id, attempt_id = uuid4(), uuid4()

    for minute in (0, 1):
        alerts.report_reminder(session, reminder_id, WHITE, attempt_id, at(minute))

    incident = _only(session)
    assert (incident.title, incident.attempt_id) == ("Weigh White W-02 now", attempt_id)
    assert inbox.new_count(session) == 1

    alerts.reminder_done(session, reminder_id, "weighed", at(3))
    alerts.report_reminder(session, reminder_id, WHITE, attempt_id, at(4))

    assert _only(session).resolved_at == at(3)
    assert _only(session).detail == "You weighed it."


def test_room_for_a_plate_is_told_once_ever(session: Session) -> None:
    plate = LinkedItem("plate", uuid4(), "The nut holder")
    alerts.report_room(session, plate.id, plate, at(0))
    assert _only(session).title == "There is room in your plan"
    assert _only(session).detail.startswith("The nut holder fits now.")

    alerts.room_gone(session, plate.id, "kept_out", at(1))
    alerts.report_room(session, plate.id, plate, at(60))

    assert _only(session).resolved_at == at(1)


def test_room_that_may_miss_the_colour_change_waste_says_so(session: Session) -> None:
    plate = LinkedItem("plate", uuid4(), "The nut holder")
    alerts.report_room(session, plate.id, plate, at(0), waste_unknown=True)

    assert _only(session).detail.endswith("Colour-change waste probably not included.")


def _finish(attempt_id: UUID, minute: float, needed: float) -> VisitForecast:
    return VisitForecast(
        visit_key="of-print",
        window_start_at=at(60),
        window_end_at=at(120),
        needed_at=at(needed),
        observed_at=at(minute),
        attempt_id=attempt_id,
    )


def test_a_print_has_one_alert_about_its_finish_that_is_news_outside_the_hours(
    session: Session,
) -> None:
    attempt_id = uuid4()
    alerts.report_visit(session, _finish(attempt_id, 1, 150))
    _see_all(session)
    alerts.report_visit(session, _finish(attempt_id, 2, 165))

    # Further out: the same alert, without a new dot. The printer moved it within the hours: closed.
    assert inbox.new_count(session) == 0
    alerts.finish_moved(session, attempt_id, at(100), at(3))

    closed = _only(session)
    assert closed.resolved_at == at(3)
    assert closed.detail.endswith("for a while. Your plan works.")


def test_a_moved_finish_that_later_falls_outside_the_hours_counts_as_new(session: Session) -> None:
    attempt_id = uuid4()
    alerts.report_visit(session, _finish(attempt_id, 1, 150))
    alerts.report_visit(session, _finish(attempt_id, 2, 100))
    _see_all(session)

    alerts.report_visit(session, _finish(attempt_id, 3, 170))

    assert _only(session).resolved_at is None
    assert inbox.new_count(session) == 1


@pytest.mark.parametrize("waste_unknown", [False, True])
def test_enough_again_says_when_the_colour_change_waste_may_be_missing(
    session: Session, waste_unknown: bool
) -> None:
    _short(session, "16", 0)
    alerts.spool_fits_again(session, WHITE.spool_id, at(1), waste_unknown=waste_unknown)

    line = " Colour-change waste probably not included." if waste_unknown else ""
    assert _only(session).detail == f"The plates of your plan fit again.{line}"


def test_a_short_spool_keeps_whether_the_other_plates_leave_out_waste(session: Session) -> None:
    for minute, waste_unknown in ((0, False), (1, True)):
        alerts.report_short_spool(
            session, WHITE, Decimal(16), (PLATE_09,), at(minute), waste_unknown=waste_unknown
        )

    assert _only(session).evidence["waste_unknown"] is True
