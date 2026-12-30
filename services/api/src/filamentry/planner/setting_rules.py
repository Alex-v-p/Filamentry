"""The rules for hours, dates, planning and filament values (docs/design/D9.md, "Behaviour:
settings"). Pure: the caller passes in what is stored.

A refusal has a code and a field. The page has the words.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from filamentry.core.errors import FieldProblem, InvalidInputError
from filamentry.planner.contracts import (
    DateKind,
    DateValues,
    HourLine,
    PlannerDate,
    PlannerValues,
)
from filamentry.planner.history_text import SLEEP_HOURS, SWAP_HOURS

_MOST_LINES = 4
_LONGEST_SLEEP_MIN = 16 * 60
_DAY_MIN = 24 * 60
_WEEK_MIN = 7 * _DAY_MIN
# Not \d: that also takes the digits of other scripts.
_CLOCK_TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]|24:00")

# Lowest and highest, both allowed. Seconds are whole minutes.
_RANGES = {
    "finish_later_s": (0, 240 * 60),
    "swap_time_s": (0, 120 * 60),
    "extra_percent": (0, 50),
    "extra_g": (0, 50),
    "weigh_old_after_days": (1, 365),
}


def refusal(code: str, detail: str, field: str, **context: Any) -> InvalidInputError:
    """The page has the words: it goes by the code and the field."""
    return InvalidInputError(
        detail, code=code, errors=[FieldProblem(field=field, message=code)], context=context
    )


# --- Clock times ----------------------------------------------------------------------------------


def _minutes(clock_time: str) -> int:
    hours, rest = clock_time.split(":")

    return int(hours) * 60 + int(rest)


def _span(line: HourLine) -> tuple[int, int]:
    """Minutes from midnight of the day it starts on."""
    first = _minutes(line.start)
    last = _minutes(line.end)

    return first, last if last > first else last + _DAY_MIN


def _check_line(line: HourLine, field: str) -> None:
    for clock_time in (line.start, line.end):
        if not _CLOCK_TIME.fullmatch(clock_time):
            raise refusal("invalid_time", "Enter a time such as 07:00.", field)

    if line.start == "24:00":
        raise refusal("start_at_24", "Use 00:00 to 23:59.", field)

    if line.start == line.end:
        raise refusal("same_start_and_end", "Start and end are the same.", field)


# --- The settings ---------------------------------------------------------------------------------


def merge_hours(
    lines: tuple[HourLine, ...] | None, field: str = "weekday_hours"
) -> tuple[HourLine, ...] | None:
    """Combine overlapping windows on the same local day before checking the week."""
    if not lines:
        return lines

    if len(lines) > _MOST_LINES:
        raise refusal("too_many_lines", "Use at most 4 lines.", field)

    for index, line in enumerate(lines):
        _check_line(line, f"{field}.{index}")

    merged: list[HourLine] = []
    for line in sorted(lines, key=_span):
        start, end = _span(line)
        if merged and start < _span(merged[-1])[1]:
            if end > _span(merged[-1])[1]:
                # A line crossing two midnights cannot be shortened to its clock times.
                combined = HourLine(merged[-1].start, line.end)
                if _span(combined)[1] != end or combined.start == combined.end:
                    return lines

                merged[-1] = combined
        else:
            merged.append(line)

    return lines if len(merged) == len(lines) else tuple(merged)


def has_swap_hours(values: PlannerValues) -> bool:
    return bool(values.weekday_hours or values.weekend_hours)


def check_values(
    values: PlannerValues,
    *,
    before: PlannerValues,
    dates: Sequence[PlannerDate],
    today: date,
    may_become_unset: bool = False,
    sleep_before_overlaps: bool = False,
) -> None:
    """``dates`` are the stored ones that aren't past. ``before`` is the present record.

    ``may_become_unset`` is kept for callers of the old Undo contract.
    ``sleep_before_overlaps``: an undo gives one reason, and D9 names the sleep hours first.
    """
    _check_ranges(values)
    _check_sleep_shape(values.sleep_hours)
    _check_lines(values)

    week = _week(values)
    sleep_changed = before.sleep_hours != values.sleep_hours

    if not sleep_before_overlaps:
        _check_overlaps(week)

    for line in week:
        _check_awake(values.sleep_hours, line, sleep_changed)

    if sleep_before_overlaps:
        _check_overlaps(week)

    week_changed = any(getattr(before, field) != getattr(values, field) for field in SWAP_HOURS)

    for home in dates:
        if home.kind is not DateKind.HOME:
            continue

        if sleep_changed:
            _check_home_awake(values.sleep_hours, home, "sleep_over_dates", SLEEP_HOURS)

        if week_changed:
            _check_week_beside_home(values, home, dates, today)


def _check_ranges(values: PlannerValues) -> None:
    for field, (lowest, highest) in _RANGES.items():
        value = getattr(values, field)
        is_whole_minutes = not field.endswith("_s") or value % 60 == 0
        has_one_decimal = not isinstance(value, Decimal) or value == round(value, 1)

        if not (lowest <= value <= highest and is_whole_minutes and has_one_decimal):
            raise refusal(
                "out_of_range",
                "This value is not allowed.",
                field,
                lowest=lowest,
                highest=highest,
            )


def _check_sleep_shape(sleep: HourLine) -> None:
    _check_line(sleep, SLEEP_HOURS)
    start, end = _span(sleep)

    if end - start > _LONGEST_SLEEP_MIN:
        raise refusal("sleep_too_long", "Sleep at most 16 hours.", SLEEP_HOURS)


def _check_lines(values: PlannerValues) -> None:
    for field in SWAP_HOURS:
        lines = getattr(values, field) or ()

        if len(lines) > _MOST_LINES:
            raise refusal("too_many_lines", "Use at most 4 lines.", field)

        for index, line in enumerate(lines):
            _check_line(line, f"{field}.{index}")


@dataclass(frozen=True)
class _WeekLine:
    field: str
    day: int  # 0 is Monday
    line: HourLine
    start: int  # minutes from Monday 00:00
    end: int


def _week(values: PlannerValues) -> list[_WeekLine]:
    week = []

    for day in range(7):
        field = SWAP_HOURS[0 if day < 5 else 1]

        for index, line in enumerate(getattr(values, field) or ()):
            start, end = _span(line)
            offset = day * _DAY_MIN
            week.append(_WeekLine(f"{field}.{index}", day, line, offset + start, offset + end))

    return week


def _check_overlaps(week: Sequence[_WeekLine]) -> None:
    """Per real night: past midnight meets the next day's lines, and Sunday meets Monday."""
    for number, first in enumerate(week):
        for second in week[number + 1 :]:
            for shift in (-_WEEK_MIN, 0, _WEEK_MIN):
                if first.start < second.end + shift and second.start + shift < first.end:
                    raise refusal(
                        "hours_overlap",
                        "These hours overlap.",
                        second.field,
                        other=first.field,
                        day=second.day,
                    )


# --- Against the sleep hours ----------------------------------------------------------------------


def _asleep_at(sleep: HourLine, start: int, end: int) -> str | None:
    """Which end of the hours lies in a night, or None when they don't meet one."""
    sleep_start, sleep_end = _span(sleep)

    for day in range(start // _DAY_MIN - 1, end // _DAY_MIN + 1):
        night_start = day * _DAY_MIN + sleep_start
        night_end = day * _DAY_MIN + sleep_end

        if start < night_end and night_start < end:
            return "asleep_at_start" if night_start <= start else "asleep_at_end"

    return None


def _check_awake(sleep: HourLine, line: _WeekLine, sleep_changed: bool) -> None:
    code = _asleep_at(sleep, line.start, line.end)

    if code is None:
        return

    if sleep_changed:
        raise refusal(
            "sleep_over_hours",
            "You have hours in this time.",
            SLEEP_HOURS,
            line=line.field,
            start=line.line.start,
            end=line.line.end,
            day=line.day,
        )

    raise refusal(
        code,
        "These hours are in your sleep hours.",
        line.field,
        sleep_from=sleep.start,
        sleep_until=sleep.end,
        day=line.day,
    )


def _home_line(home: DateValues) -> HourLine:
    return HourLine(home.from_time, home.until_time)


def _check_home_awake(sleep: HourLine, home: DateValues, code: str | None, field: str) -> None:
    """Without a ``code``, it says which end lies in the night."""
    asleep_at = _asleep_at(sleep, *_span(_home_line(home)))

    if asleep_at is not None:
        raise refusal(
            code or asleep_at,
            "These hours are in your sleep hours.",
            field,
            sleep_from=sleep.start,
            sleep_until=sleep.end,
            first_day=home.first_day.isoformat(),
        )


# --- Days at home against the days beside them ----------------------------------------------------


@dataclass(frozen=True)
class _HomeOverlap:
    field: str  # of the days at home: their start or their end
    other: str  # the line of the week, or "dates" for other days at home
    line: HourLine
    home_day: date  # the one of the days at home that are checked
    other_day: date


def _lines_on(
    day: date, values: PlannerValues, others: Sequence[DateValues]
) -> list[tuple[str, HourLine]]:
    """The hours that start on this day: those of days at home replace the weekly ones."""
    for other in others:
        if other.kind is DateKind.HOME and other.first_day <= day <= other.last_day:
            return [("dates", _home_line(other))]

    field = SWAP_HOURS[0 if day.weekday() < 5 else 1]

    return [(f"{field}.{index}", line) for index, line in enumerate(getattr(values, field) or ())]


def _is_away(moment: int, others: Sequence[DateValues]) -> bool:
    """``moment`` in minutes, counted from day 0 of the calendar."""
    return any(
        other.first_day.toordinal() * _DAY_MIN + _minutes(other.from_time)
        <= moment
        < other.last_day.toordinal() * _DAY_MIN + _minutes(other.until_time)
        for other in others
        if other.kind is DateKind.AWAY
    )


def _overlap_beside(
    home: DateValues, values: PlannerValues, others: Sequence[DateValues], today: date
) -> _HomeOverlap | None:
    """Hours past midnight, of the day before the first one or of the last one itself."""
    one_day = timedelta(days=1)
    beside = [("until_time", home.last_day, home.last_day + one_day)]

    # The night before days that started earlier is over.
    if home.first_day >= today:
        beside.insert(0, ("from_time", home.first_day, home.first_day - one_day))

    for field, home_day, other_day in beside:
        home_start, home_end = (
            home_day.toordinal() * _DAY_MIN + minute for minute in _span(_home_line(home))
        )

        for other, line in _lines_on(other_day, values, others):
            start, end = (other_day.toordinal() * _DAY_MIN + minute for minute in _span(line))
            overlap_start = max(home_start, start)

            if overlap_start < min(home_end, end) and not _is_away(overlap_start, others):
                return _HomeOverlap(field, other, line, home_day, other_day)

    return None


def _check_week_beside_home(
    values: PlannerValues, home: PlannerDate, dates: Sequence[PlannerDate], today: date
) -> None:
    others = [other for other in dates if other.id != home.id]
    overlap = _overlap_beside(home, values, others, today)

    if overlap is not None and overlap.other != "dates":
        raise refusal(
            "hours_overlap",
            "These hours overlap with days at home.",
            overlap.other,
            other="dates",
            first_day=home.first_day.isoformat(),
            last_day=home.last_day.isoformat(),
            date=overlap.home_day.isoformat(),
        )


# --- Dates ----------------------------------------------------------------------------------------


def check_dates(
    wanted: DateValues, values: PlannerValues, others: Sequence[PlannerDate], today: date
) -> None:
    """The order of the times, and for days at home the sleep hours and the hours beside them.

    ``values`` is the present record, ``others`` the other stored dates that aren't past.
    """
    if wanted.last_day < wanted.first_day:
        raise refusal("last_day_before_first", "End on or after the first day.", "last_day")

    if wanted.kind is DateKind.AWAY:
        _check_away_times(wanted)

        return

    _check_line(_home_line(wanted), "until_time")
    _check_home_awake(values.sleep_hours, wanted, None, "from_time")
    overlap = _overlap_beside(wanted, values, others, today)

    if overlap is not None:
        raise refusal(
            "hours_overlap",
            "These hours overlap with the hours of the day beside them.",
            overlap.field,
            other=overlap.other,
            start=overlap.line.start,
            end=overlap.line.end,
            date=overlap.other_day.isoformat(),
        )


def _check_away_times(wanted: DateValues) -> None:
    for clock_time, field in ((wanted.from_time, "from_time"), (wanted.until_time, "until_time")):
        if not _CLOCK_TIME.fullmatch(clock_time):
            raise refusal("invalid_time", "Enter a time such as 07:00.", field)

    if wanted.from_time == "24:00":
        raise refusal("start_at_24", "Use 00:00 to 23:59.", "from_time")

    starts = (wanted.first_day.toordinal(), _minutes(wanted.from_time))
    ends = (wanted.last_day.toordinal(), _minutes(wanted.until_time))

    if ends <= starts:
        raise refusal("ends_before_start", "End after the start.", "until_time")
