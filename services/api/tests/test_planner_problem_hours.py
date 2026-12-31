"""The owner's hours as the engine gets them, with days that are only partly away."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta

import pytest

from filamentry.core.clock import local_timezone
from filamentry.planner.contracts import HourLine, PlannerDate, PlannerValues
from filamentry.planner.engine.calendar import Calendar, to_instant
from filamentry.planner.first_moment import operator_hours
from filamentry.planner.problem.hours import hours_for_engine, longest_between_nights_s
from tests.test_planner_first_moment import HOURS, WEEKEND_AWAY, away

FRIDAY = date(2026, 1, 23)


def windows(
    settings: PlannerValues, dates: Sequence[PlannerDate], first_day: date = FRIDAY, days: int = 4
) -> list[str]:
    calendar = Calendar(hours_for_engine(settings, dates), first_day, days)
    zone = local_timezone()

    return [
        f"{to_instant(one.begin).astimezone(zone):%a %H:%M}"
        f"-{to_instant(one.end).astimezone(zone):%a %H:%M}"
        for one in calendar.windows
        if to_instant(one.end).astimezone(zone).date() >= first_day
    ]


def test_away_from_a_time_to_a_time() -> None:
    """D9, criterion 11: from 24 January 09:00 to 25 January 20:00."""
    assert windows(HOURS, [away(*WEEKEND_AWAY)]) == [
        "Fri 07:00-Fri 08:00",
        "Fri 18:00-Fri 23:00",
        "Sun 20:00-Sun 23:00",
        "Mon 07:00-Mon 08:00",
        "Mon 18:00-Mon 23:00",
    ]


def test_an_evening_past_midnight_is_cut_where_you_leave_and_return() -> None:
    late = replace(
        HOURS,
        weekday_hours=(HourLine("18:00", "02:00"),),
        weekend_hours=(HourLine("18:00", "02:00"),),
        sleep_hours=HourLine("03:00", "09:00"),
    )

    # Leaving on Saturday at 01:00 cuts the line of Friday evening.
    assert windows(late, [away("2026-01-24", "01:00", "2026-01-25", "20:00")])[1:3] == [
        "Fri 18:00-Sat 01:00",
        "Sun 20:00-Mon 02:00",
    ]
    # Back on Sunday at 01:00, in the middle of the line of Saturday evening.
    assert windows(late, [away("2026-01-24", "12:00", "2026-01-25", "01:00")])[1:4] == [
        "Fri 18:00-Sat 02:00",
        "Sun 01:00-Sun 02:00",
        "Sun 18:00-Mon 02:00",
    ]


@pytest.mark.parametrize(
    "dates",
    [
        (),
        (WEEKEND_AWAY,),
        (WEEKEND_AWAY, ("2026-01-27", "08:00", "2026-01-28", "19:00")),
        (("2026-01-20", "08:00", "2026-02-20", "19:00"),),
    ],
)
def test_the_week_and_the_days_written_out_give_the_same_hours(
    dates: tuple[tuple[str, str, str, str], ...],
) -> None:
    stored = [away(*one) for one in dates]
    written_out = Calendar(operator_hours(HOURS, stored, FRIDAY, 40), FRIDAY, 40)

    assert Calendar(hours_for_engine(HOURS, stored), FRIDAY, 40).windows == written_out.windows


def test_the_longest_print_between_two_nights_follows_the_settings() -> None:
    """D5: 15 h 45 min, and 15 h 30 min with half an hour for a swap."""
    assert timedelta(seconds=longest_between_nights_s(HOURS)) == timedelta(hours=15, minutes=45)
    assert longest_between_nights_s(replace(HOURS, swap_time_s=1800)) == (15 * 60 + 30) * 60
