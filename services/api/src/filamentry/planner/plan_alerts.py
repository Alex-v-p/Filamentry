"""What the accepted plan tells ``alerts``: a visit that moved, a short spool, room in the plan."""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import LinkedItem
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import ReminderEnd, SpoolSubject, VisitForecast
from filamentry.planner.engine.calendar import Calendar, to_instant, to_seconds
from filamentry.planner.follow.facts import OpenPrint, PlanNow, read_plan_now
from filamentry.planner.follow.filament import PlanFilament
from filamentry.planner.follow.forecast import calendar_of
from filamentry.planner.follow.names import Names
from filamentry.planner.follow.panels import runs_with_room
from filamentry.planner.plan_contracts import Forecast, ForecastVisit, PlanLeftOutReason, PlanRun
from filamentry.spools.contracts import SpoolStock

_NEEDED_STEP_S = 5 * 60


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
    """While something prints, the next visit is about the end of that print."""
    _close_finishes_that_are_over(now)

    # Nobody knows when the running print ends, so nothing is known about the visits either.
    if not forecast.has_clock_times:
        return

    visit = forecast.visits[0] if forecast.visits else None
    running = now.running[-1] if now.running else None
    visit_key = None if visit is None or running is not None else _visit_key(now, visit)
    alerts.close_other_visits(now.session, now.source.printer_id, visit_key, now.now)

    if visit is None:
        return

    planned = _planned_window(now, visit, calendar_of(now))

    if planned is None:
        return

    if running is not None:
        _report_finish(now, running, planned)
        return

    starts_at, ends_at = planned
    alerts.report_visit(
        now.session,
        VisitForecast(
            visit_key=_visit_key(now, visit),
            window_start_at=starts_at,
            window_end_at=ends_at,
            needed_at=_rounded(visit),
            observed_at=now.now,
            printer_id=now.source.printer_id,
            simulated=now.plan.is_demo,
        ),
    )


def _visit_key(now: PlanNow, visit: ForecastVisit) -> str:
    first = visit.starts[0] if visit.starts else "last"

    return f"{now.plan.plan_id}:{first}"


def _report_finish(now: PlanNow, running: OpenPrint, planned: tuple[datetime, datetime]) -> None:
    """It fits as long as the plates can still be swapped in the planned hours. A print that ends
    earlier just waits on the bed, so that is never outside them."""
    if running.ends_at is None:
        return

    starts_at, ends_at = planned
    swap_time = timedelta(seconds=now.plan.made_with.settings.swap_time_s)
    earliest = starts_at if running.started_at is None else min(starts_at, running.started_at)
    latest = max(earliest, ends_at - swap_time)
    finish_at = _to_step(running.ends_at)

    # Rounding never decides whether it fits.
    if (finish_at > latest) != (running.ends_at > latest):
        finish_at = running.ends_at

    alerts.report_visit(
        now.session,
        VisitForecast(
            visit_key=str(running.attempt_id),
            window_start_at=earliest,
            window_end_at=latest,
            needed_at=max(finish_at, earliest),
            observed_at=now.now,
            printer_id=now.source.printer_id,
            attempt_id=running.attempt_id,
            simulated=running.print.is_demo,
            about=(LinkedItem("attempt", running.attempt_id, running.print.name),),
        ),
    )


def _close_finishes_that_are_over(now: PlanNow) -> None:
    """A print that was written down by hand is over by its estimate, which no printer reports."""
    for one in now.open_prints:
        if one.has_ended:
            alerts.resolve(
                now.session,
                alerts.finish_key(one.attempt_id),
                now.now,
                facts={"print_ended": True},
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
    rounded = _to_step(visit.first_action_at)

    return min(max(rounded, visit.window_start_at), visit.window_end_at)


def _to_step(moment: datetime) -> datetime:
    seconds = round(moment.timestamp() / _NEEDED_STEP_S) * _NEEDED_STEP_S

    return moment + timedelta(seconds=seconds - moment.timestamp())


def _report_spools(now: PlanNow) -> None:
    filament = PlanFilament(now)
    names = Names(now)
    short = {one.spool_id: one for one in filament.shortages()}

    # Also the spools that an earlier plan used: what was short for that one is over.
    for spool_id in dict.fromkeys((*filament.spool_ids, *filament.stock)):
        one = short.get(spool_id)
        waste_unknown = any(
            _misses_waste(now, run)
            for run in now.to_print
            if any(line.spool_id == spool_id for line in run.lines)
        )

        if one is None:
            alerts.spool_fits_again(now.session, spool_id, now.now, waste_unknown=waste_unknown)
            continue

        alerts.report_short_spool(
            now.session,
            subject_of(names.stock(spool_id)),
            one.short_g,
            [LinkedItem("planned_run", run_id, names.name(run_id)) for run_id in one.run_ids],
            now.now,
            waste_unknown=waste_unknown,
        )


def _misses_waste(now: PlanNow, run: PlanRun) -> bool:
    """Its grams come from a file that may leave out the filament of a colour change."""
    plate = now.plates.get(run.plate_id)

    return plate is not None and plate.colour_change_waste is not None


def _report_room(now: PlanNow) -> None:
    names = Names(now)
    filament = PlanFilament(now)
    with_room = {run.run_id for run in runs_with_room(now, filament)}

    for run in now.plan.runs:
        if run.left_out is None or run.left_out.reason is not PlanLeftOutReason.TOO_LITTLE_FILAMENT:
            continue

        if run.run_id in with_room:
            plate = LinkedItem("plate", run.plate_id, names.name(run.run_id))
            alerts.report_room(
                now.session,
                run.plate_id,
                plate,
                now.now,
                simulated=now.plan.is_demo,
                waste_unknown=_misses_waste(now, run),
            )
        elif filament.shortage_of_left_out(run) != 0:
            alerts.room_gone(now.session, run.plate_id, "no_longer_fits", now.now)

    for run in now.to_print:
        alerts.room_gone(now.session, run.plate_id, "planned", now.now)


def room_is_kept_out(session: Session, plate_id: UUID, at: datetime) -> None:
    """ "Keep it left out" closes the alert, and it never comes back for that plate."""
    alerts.room_gone(session, plate_id, "kept_out", at)


# --- Reminders ------------------------------------------------------------------------------------


def remind(
    session: Session, reminder_id: UUID, spool: SpoolStock, ended: LinkedItem, at: datetime
) -> None:
    """``ended`` is the print that the reminder waited for."""
    alerts.report_reminder(session, reminder_id, subject_of(spool, ended), ended.id, at)


def reminder_is_done(session: Session, reminder_id: UUID, how: ReminderEnd, at: datetime) -> None:
    alerts.reminder_done(session, reminder_id, how, at)


def reminder_is_withdrawn(session: Session, reminder_id: UUID, at: datetime) -> None:
    alerts.reminder_withdrawn(session, reminder_id, at)


def subject_of(spool: SpoolStock, of_print: LinkedItem | None = None) -> SpoolSubject:
    return SpoolSubject(
        spool_id=spool.spool_id,
        name=spool.label,
        code=spool.code or spool.label,
        print=of_print,
        simulated=spool.simulated,
    )
