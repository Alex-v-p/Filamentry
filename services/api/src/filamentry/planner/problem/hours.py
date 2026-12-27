"""The owner's hours for the engine: the weekly lines, with the dates that differ from them.

A calculation can look a year ahead, so the week goes in as a week. Only the days around the stored
dates are written out, because the engine knows whole days away and an owner leaves at a time of
day.
"""

from collections.abc import Sequence
from datetime import date, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.clock import local_timezone
from filamentry.planner import stored_dates
from filamentry.planner.contracts import HourLine, PlannerDate, PlannerValues
from filamentry.planner.engine.types import (
    DayException,
    DayKind,
    OperatorHours,
    SleepHours,
    TimeSpan,
    WeeklyWindow,
)
from filamentry.planner.first_moment import operator_hours
from filamentry.planner.models import DateRow

_DAY_S = 24 * 60 * 60


def dates_from(session: Session, day: date) -> list[PlannerDate]:
    """Those that end the day before or later: hours of that day can run past midnight."""
    rows = session.scalars(
        select(DateRow).where(DateRow.last_day >= day - timedelta(days=1)).order_by(DateRow.id)
    )

    return [stored_dates.date_of(row) for row in rows]


def hours_for_engine(settings: PlannerValues, dates: Sequence[PlannerDate]) -> OperatorHours:
    sleep = settings.sleep_hours

    return OperatorHours(
        timezone=local_timezone().key,
        weekly=tuple(
            WeeklyWindow(weekday, _span(line))
            for weekday in range(7)
            for line in _lines_on(weekday, settings)
        ),
        exceptions=_other_days(settings, dates),
        sleep=SleepHours(_span(sleep)),
    )


def longest_between_nights_s(settings: PlannerValues) -> int:
    """The longest print that fits between two nights, after the swap it starts with."""
    sleep = _span(settings.sleep_hours)
    asleep = (_seconds(sleep.end) - _seconds(sleep.start)) % _DAY_S or _DAY_S

    return max(_DAY_S - asleep - settings.swap_time_s, 0)


def _lines_on(weekday: int, settings: PlannerValues) -> Sequence[HourLine]:
    return (settings.weekend_hours if weekday >= 5 else settings.weekday_hours) or ()


def _other_days(settings: PlannerValues, dates: Sequence[PlannerDate]) -> tuple[DayException, ...]:
    """Also the day before and after: an evening can run into the first day away."""
    days: dict[date, set[TimeSpan]] = {}

    for one in dates:
        day_count = (one.last_day - one.first_day).days + 2
        written_out = operator_hours(settings, dates, one.first_day, day_count)

        # A day at the edge of two dates: each may only know a part of it.
        for exception in written_out.exceptions:
            days.setdefault(exception.day, set()).update(exception.windows)

    return tuple(
        DayException(
            day, DayKind.CUSTOM, tuple(sorted(days[day], key=lambda span: (span.start, span.end)))
        )
        for day in sorted(days)
    )


def _span(line: HourLine) -> TimeSpan:
    return TimeSpan(_clock(line.start), _clock(line.end))


def _clock(clock_time: str) -> time:
    return time.min if clock_time == "24:00" else time.fromisoformat(clock_time)


def _seconds(moment: time) -> int:
    return (moment.hour * 60 + moment.minute) * 60
