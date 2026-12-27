"""Whether a visit was missed: the next plate could have started by now, and nobody said so.

Which visits there were follows from the print before it, so nothing is stored but the answer.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select

from filamentry.planner.engine.calendar import Calendar, to_instant, to_seconds
from filamentry.planner.follow.facts import PlanNow
from filamentry.planner.plan_contracts import Forecast, ForecastRun, MissedVisitAnswer
from filamentry.planner.plan_models import VisitAnswerRow

# Seconds are no news, and a start never is on the second.
_JUST_LATE = timedelta(minutes=1)


@dataclass(frozen=True)
class LateStart:
    """The next plate didn't start when it could."""

    run: ForecastRun
    # The start that was expected at that visit. It names the visit.
    planned_at: datetime
    # No swap fits any more in the hours of that visit.
    is_missed: bool


def late_start(now: PlanNow, forecast: Forecast, calendar: Calendar) -> LateStart | None:
    """None: the next plate isn't late, or something still prints."""
    run = next((one for one in forecast.runs if not one.has_started), None)

    if now.running or run is None or run.starts_at is None:
        return None

    swap_s = now.plan.made_with.settings.swap_time_s
    free_from = _free_from(now, run)

    if free_from is None:
        return None

    expected = calendar.attended.fit(to_seconds(free_from), swap_s)

    if expected is None:
        return None

    moment = to_seconds(now.now)
    missed = None

    # The last one that is over counts: each next missed visit asks again.
    while expected is not None and calendar.windows[expected.window].end < moment + swap_s:
        missed = expected
        expected = calendar.attended.fit(calendar.windows[expected.window].end + 1, swap_s)

    if missed is not None:
        # While the next hours have begun too, that visit is late and not yet missed.
        return LateStart(run, to_instant(missed.end), is_missed=True)

    if expected is None or run.starts_at - to_instant(expected.end) < _JUST_LATE:
        return None

    return LateStart(run, to_instant(expected.end), is_missed=False)


def _free_from(now: PlanNow, run: ForecastRun) -> datetime | None:
    """Since when the plate could start: the end of the last print, but not before its place in the
    plan when it is the first one."""
    ends = [
        *(one.ends_at for one in now.started if one.ends_at is not None),
        *(one.ends_at for one in now.open_prints if one.ends_at is not None),
    ]
    planned = next(one for one in now.plan.runs if one.run_id == run.run_id)
    swap_time = timedelta(seconds=now.plan.made_with.settings.swap_time_s)

    if not now.started and planned.starts_at is not None:
        ends.append(planned.starts_at - swap_time)

    return max(ends, default=None)


def answer_of(now: PlanNow, late: LateStart) -> MissedVisitAnswer | None:
    found = now.session.scalar(
        select(VisitAnswerRow.answer).where(
            VisitAnswerRow.plan_id == now.plan.plan_id,
            VisitAnswerRow.run_id == late.run.run_id,
            VisitAnswerRow.planned_at == late.planned_at,
        )
    )

    return None if found is None else MissedVisitAnswer(found)
