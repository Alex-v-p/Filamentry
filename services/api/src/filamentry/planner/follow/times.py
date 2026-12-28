"""The timeline, "When you're needed" and the totals of now, made from the forecast."""

from datetime import date, datetime, time, timedelta
from uuid import UUID

from filamentry.core.clock import local_timezone
from filamentry.planner.engine.calendar import Calendar, Span, to_instant
from filamentry.planner.follow.facts import PlanNow
from filamentry.planner.follow.rows import PlanRows
from filamentry.planner.plan_contracts import Forecast, ForecastRun, ForecastVisit
from filamentry.planner.schemas_plan import (
    DayView,
    SpanView,
    TotalsView,
    VisitStepView,
    VisitView,
)

# --- When you're needed ---------------------------------------------------------------------------


def visit_views(now: PlanNow, forecast: Forecast, rows: PlanRows) -> list[VisitView]:
    runs = {one.run_id: one for one in forecast.runs}
    planned = {run.run_id: run for run in now.plan.runs}
    checked = {one.waits_for_fit_of for one in forecast.runs if one.waits_for_fit_of is not None}
    views = []
    on_bed: UUID | None = None

    for visit in forecast.visits:
        on_bed = _on_bed_before(visit, on_bed)
        steps = []

        for run_id in visit.starts:
            one = runs[run_id]
            assert one.swap_from is not None  # noqa: S101 - a visit only holds plates with times
            steps.append(
                VisitStepView(
                    at=one.swap_from,
                    is_tentative=one.starts_tentative,
                    takes_off=rows.names.plate_if_planned(on_bed),
                    starts=rows.names.plate(run_id),
                    lines=rows.lines(planned[run_id]),
                    checks_fit_of=(
                        rows.names.plate_if_planned(on_bed) if on_bed in checked else None
                    ),
                )
            )
            on_bed = run_id

        if takes_off_last(visit):
            steps.append(_last_step(forecast, visit, rows, on_bed, is_checked=on_bed in checked))

        views.append(
            VisitView(
                window_start_at=visit.window_start_at,
                window_end_at=visit.window_end_at,
                is_tentative=any(step.is_tentative for step in steps),
                steps=steps,
            )
        )

    return views


def takes_off_last(visit: ForecastVisit) -> bool:
    """After the last plate nothing starts any more, so there is one more thing taken off."""
    return not visit.starts or visit.takes_off[-1:] == visit.starts[-1:]


def _on_bed_before(visit: ForecastVisit, on_bed: UUID | None) -> UUID | None:
    if on_bed is not None:
        return on_bed

    first = visit.takes_off[:1]

    return first[0] if first and first[0] not in visit.starts else None


def _last_step(
    forecast: Forecast,
    visit: ForecastVisit,
    rows: PlanRows,
    on_bed: UUID | None,
    *,
    is_checked: bool,
) -> VisitStepView:
    return VisitStepView(
        at=forecast.off_bed_at or visit.first_action_at,
        is_tentative=end_is_tentative(forecast),
        takes_off=rows.names.plate_if_planned(on_bed),
        starts=None,
        lines=[],
        checks_fit_of=rows.names.plate_if_planned(on_bed) if is_checked else None,
    )


def end_is_tentative(forecast: Forecast) -> bool:
    return any(one.ends_tentative for one in forecast.runs)


# --- The timeline ---------------------------------------------------------------------------------


def day_views(forecast: Forecast, calendar: Calendar) -> list[DayView]:
    """From the first day of the plan to the last. A day of a clock change is 23 or 25 hours."""
    moments = [
        moment
        for one in forecast.runs
        for moment in (one.starts_at, one.ends_at)
        if moment is not None
    ]

    if forecast.off_bed_at is not None:
        moments.append(forecast.off_bed_at)

    if not moments:
        return []

    first = local_day(min(moments))
    last = local_day(max(moments))

    return [
        _day_view(first + timedelta(days=number), calendar)
        for number in range((last - first).days + 1)
    ]


def _day_view(day: date, calendar: Calendar) -> DayView:
    starts_at = _midnight(day)
    ends_at = _midnight(day + timedelta(days=1))

    return DayView(
        day=day,
        starts_at=starts_at,
        ends_at=ends_at,
        swap_hours=_within(calendar.windows, starts_at, ends_at),
        asleep=_within(calendar.sleeps, starts_at, ends_at),
    )


def _within(spans: tuple[Span, ...], starts_at: datetime, ends_at: datetime) -> list[SpanView]:
    found = []

    for span in spans:
        from_at = max(to_instant(span.begin), starts_at)
        until_at = min(to_instant(span.end), ends_at)

        if from_at < until_at:
            found.append(SpanView(from_at=from_at, until_at=until_at))

    return found


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=local_timezone())


def local_day(moment: datetime) -> date:
    return moment.astimezone(local_timezone()).date()


# --- Totals ---------------------------------------------------------------------------------------


def totals_now(now: PlanNow, forecast: Forecast, rows: PlanRows, calendar: Calendar) -> TotalsView:
    """What is still to be done. One plate without times makes every total about time unknown."""
    coming = [one for one in forecast.runs if not one.has_started]
    left_s = _printing_left_s(now, coming)
    swap_s = len(coming) * now.plan.made_with.settings.swap_time_s
    end = forecast.last_print_ends_at
    has_times = forecast.has_clock_times and end is not None and left_s is not None
    waiting_s = None

    # The end of a plan from another source is on another clock than now.
    is_on_this_clock = now.is_followed and not now.needs_new_plan

    if is_on_this_clock and has_times and end is not None and left_s is not None:
        waiting_s = max(int((end - now.now).total_seconds()) - left_s - swap_s, 0)

    return TotalsView(
        plates_planned=len(forecast.runs),
        plates_total=len(rows.all),
        reserved_g=rows.filament.reserved_g(),
        print_s=left_s if has_times else None,
        swap_s=swap_s if has_times else None,
        waiting_s=waiting_s,
        visits=len(forecast.visits) if has_times else None,
        night_ends=_night_ends(coming, calendar) if has_times else None,
        spool_loads=rows.slots.loads,
        last_print_ends_at=end,
        off_bed_at=forecast.off_bed_at,
        fastest_ends_at=now.plan.totals.fastest_ends_at,
        fastest_visits=now.plan.totals.fastest_visits,
    )


def _printing_left_s(now: PlanNow, coming: list[ForecastRun]) -> int | None:
    """Of the plates that haven't started, and what is left of the running print."""
    total = 0

    for one in coming:
        if one.starts_at is None or one.ends_at is None:
            return None

        total += int((one.ends_at - one.starts_at).total_seconds())

    for running in now.running:
        if running.ends_at is None:
            return None

        total += max(int((running.ends_at - now.now).total_seconds()), 0)

    return total


def _night_ends(coming: list[ForecastRun], calendar: Calendar) -> int:
    return sum(
        one.ends_at is not None and calendar.sleep_at(int(one.ends_at.timestamp())) is not None
        for one in coming
    )
