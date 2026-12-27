"""What the accepted plan tells ``alerts``: a visit that moved, a short spool, room in the plan.

``alerts.service`` has ``report_visit`` already. The others are being built (d7-d8-plan, 1.9), so
until they are merged ``_alerts`` says nothing. Connecting them is this file alone: import
``SpoolSubject`` from ``alerts.contracts`` and let ``_alerts`` be ``alerts.service``, which still
needs ``reminder_withdrawn`` for that.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import LinkedItem
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import VisitForecast
from filamentry.planner.engine.calendar import Calendar, to_instant, to_seconds
from filamentry.planner.follow.facts import PlanNow, read_plan_now
from filamentry.planner.follow.filament import PlanFilament
from filamentry.planner.follow.forecast import calendar_of
from filamentry.planner.follow.names import Names
from filamentry.planner.follow.panels import runs_with_room
from filamentry.planner.plan_contracts import Forecast, ForecastVisit, PlanLeftOutReason
from filamentry.spools.contracts import SpoolStock

_NEEDED_STEP_S = 5 * 60


# --- The calls that alerts doesn't have yet -------------------------------------------------------


@dataclass(frozen=True)
class SpoolSubject:
    """As in ``alerts.contracts`` once that is merged."""

    spool_id: UUID
    name: str
    code: str
    print: LinkedItem | None = None
    simulated: bool = False


type ReminderEnd = Literal["weighed", "confirmed"]
type RoomEnd = Literal["planned", "kept_out", "no_longer_fits"]


class AlertsOfPlan(Protocol):
    def report_short_spool(
        self,
        session: Session,
        about: SpoolSubject,
        short_g: Decimal,
        plates: Sequence[LinkedItem],
        observed_at: datetime,
    ) -> None: ...

    def spool_fits_again(self, session: Session, spool_id: UUID, at: datetime) -> None: ...

    def report_reminder(
        self,
        session: Session,
        reminder_id: UUID,
        about: SpoolSubject,
        attempt_id: UUID,
        observed_at: datetime,
    ) -> None: ...

    def reminder_done(
        self, session: Session, reminder_id: UUID, how: ReminderEnd, at: datetime
    ) -> None: ...

    # The owner took the reminder away, or its print hasn't ended after all. ``report_reminder``
    # with the same reminder may follow, and is news again.
    def reminder_withdrawn(self, session: Session, reminder_id: UUID, at: datetime) -> None: ...

    def report_room(
        self, session: Session, plate_id: UUID, plate: LinkedItem, observed_at: datetime
    ) -> None: ...

    def room_gone(self, session: Session, plate_id: UUID, how: RoomEnd, at: datetime) -> None: ...


class _NotConnected:
    def report_short_spool(
        self,
        session: Session,
        about: SpoolSubject,
        short_g: Decimal,
        plates: Sequence[LinkedItem],
        observed_at: datetime,
    ) -> None:
        return None

    def spool_fits_again(self, session: Session, spool_id: UUID, at: datetime) -> None:
        return None

    def report_reminder(
        self,
        session: Session,
        reminder_id: UUID,
        about: SpoolSubject,
        attempt_id: UUID,
        observed_at: datetime,
    ) -> None:
        return None

    def reminder_done(
        self, session: Session, reminder_id: UUID, how: ReminderEnd, at: datetime
    ) -> None:
        return None

    def reminder_withdrawn(self, session: Session, reminder_id: UUID, at: datetime) -> None:
        return None

    def report_room(
        self, session: Session, plate_id: UUID, plate: LinkedItem, observed_at: datetime
    ) -> None:
        return None

    def room_gone(self, session: Session, plate_id: UUID, how: RoomEnd, at: datetime) -> None:
        return None


_alerts: AlertsOfPlan = _NotConnected()


# --- What the plan tells --------------------------------------------------------------------------


def report_plan(session: Session, forecast: Forecast) -> None:
    """The needed moment is rounded to 5 minutes, and a visit is named by its plan and first plate,
    so a forecast that wobbles is no news. A demo plan with another source raises nothing."""
    now = read_plan_now(session)

    if now is None or not now.is_followed or now.plan.plan_id != forecast.plan_id:
        return

    _report_visit(now, forecast)
    _report_spools(now)
    _report_room(now)


def _report_visit(now: PlanNow, forecast: Forecast) -> None:
    if not forecast.visits:
        return

    visit = forecast.visits[0]
    planned = _planned_window(now, visit, calendar_of(now))

    if planned is None:
        return

    starts_at, ends_at = planned
    first = visit.starts[0] if visit.starts else "last"
    alerts.report_visit(
        now.session,
        VisitForecast(
            visit_key=f"{now.plan.plan_id}:{first}",
            window_start_at=starts_at,
            window_end_at=ends_at,
            needed_at=_rounded(visit),
            observed_at=now.now,
            printer_id=now.source.printer_id,
            simulated=now.plan.is_demo,
        ),
    )


def _planned_window(
    now: PlanNow, visit: ForecastVisit, calendar: Calendar
) -> tuple[datetime, datetime] | None:
    """The line of hours in which the plan had the first swap of this visit."""
    if visit.starts:
        run = next(one for one in now.plan.runs if one.run_id == visit.starts[0])
        planned_at = run.starts_at
    else:
        planned_at = now.plan.totals.off_bed_at

    window = None if planned_at is None else calendar.window_at(to_seconds(planned_at))

    if window is None:
        return None

    span = calendar.windows[window]

    return to_instant(span.begin), to_instant(span.end)


def _rounded(visit: ForecastVisit) -> datetime:
    """Never outside the hours that it really is in."""
    seconds = round(visit.first_action_at.timestamp() / _NEEDED_STEP_S) * _NEEDED_STEP_S
    rounded = visit.first_action_at + timedelta(seconds=seconds - visit.first_action_at.timestamp())

    return min(max(rounded, visit.window_start_at), visit.window_end_at)


def _report_spools(now: PlanNow) -> None:
    filament = PlanFilament(now)
    names = Names(now)
    short = {one.spool_id: one for one in filament.shortages()}

    for spool_id in filament.spool_ids:
        one = short.get(spool_id)

        if one is None:
            _alerts.spool_fits_again(now.session, spool_id, now.now)
            continue

        _alerts.report_short_spool(
            now.session,
            subject_of(names.stock(spool_id)),
            one.short_g,
            [LinkedItem("planned_run", run_id, names.name(run_id)) for run_id in one.run_ids],
            now.now,
        )


def _report_room(now: PlanNow) -> None:
    names = Names(now)
    filament = PlanFilament(now)
    with_room = {run.run_id for run in runs_with_room(now, filament)}

    for run in now.plan.runs:
        if run.left_out is None or run.left_out.reason is not PlanLeftOutReason.TOO_LITTLE_FILAMENT:
            continue

        if run.run_id in with_room:
            plate = LinkedItem("plate", run.plate_id, names.name(run.run_id))
            _alerts.report_room(now.session, run.plate_id, plate, now.now)
        elif filament.shortage_of_left_out(run) != 0:
            _alerts.room_gone(now.session, run.plate_id, "no_longer_fits", now.now)

    for run in now.to_print:
        _alerts.room_gone(now.session, run.plate_id, "planned", now.now)


def room_is_kept_out(session: Session, plate_id: UUID, at: datetime) -> None:
    """ "Keep it left out" closes the alert, and it never comes back for that plate."""
    _alerts.room_gone(session, plate_id, "kept_out", at)


# --- Reminders ------------------------------------------------------------------------------------


def remind(
    session: Session, reminder_id: UUID, spool: SpoolStock, attempt_id: UUID, at: datetime
) -> None:
    _alerts.report_reminder(session, reminder_id, subject_of(spool), attempt_id, at)


def reminder_is_done(session: Session, reminder_id: UUID, how: ReminderEnd, at: datetime) -> None:
    _alerts.reminder_done(session, reminder_id, how, at)


def reminder_is_withdrawn(session: Session, reminder_id: UUID, at: datetime) -> None:
    _alerts.reminder_withdrawn(session, reminder_id, at)


def subject_of(spool: SpoolStock) -> SpoolSubject:
    return SpoolSubject(
        spool_id=spool.spool_id,
        name=spool.label,
        code=spool.code or spool.label,
        simulated=spool.simulated,
    )
