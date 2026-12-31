"""When a print could start and come off the bed, with the sample hours of the design.

Monday to Friday 07:00 to 08:00 and 18:00 to 23:00, Saturday and Sunday 09:00 to 23:00, asleep from
23:00 to 07:00, 15 min for a swap. 15 January 2026 is a Thursday.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import local_timezone
from filamentry.core.settings import get_settings
from filamentry.core.signals import SignalState
from filamentry.planner import service as planner
from filamentry.planner import stored_dates
from filamentry.planner.contracts import (
    DateKind,
    HourLine,
    PlannerDate,
    PlannerValues,
    PlanTimes,
    TimesLimit,
)
from filamentry.planner.first_moment import times_from
from filamentry.printer import signals
from filamentry.printer.contracts import PrinterStatus
from filamentry.printer.models import Job
from tests.filament_scene import Scene, empty_scene, follow, signal

HOURS = PlannerValues(
    weekday_hours=(HourLine("07:00", "08:00"), HourLine("18:00", "23:00")),
    weekend_hours=(HourLine("09:00", "23:00"),),
    sleep_hours=HourLine("23:00", "07:00"),
    prints_may_run_overnight=True,
    avoid_night_ends=False,
    fewer_loads=True,
    avoid_leftovers=True,
    finish_later_s=1800,
    swap_time_s=900,
    extra_percent=Decimal(8),
    extra_g=Decimal(3),
    weigh_old_after_days=30,
)
# 24 January 09:00 to 25 January 20:00, the sample date of the design.
WEEKEND_AWAY = ("2026-01-24", "09:00", "2026-01-25", "20:00")


def local(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=local_timezone())


def away(first_day: str, from_time: str, last_day: str, until_time: str) -> PlannerDate:
    return PlannerDate(
        DateKind.AWAY,
        date.fromisoformat(first_day),
        from_time,
        date.fromisoformat(last_day),
        until_time,
        id=uuid4(),
        is_demo=False,
        version=1,
    )


def times(
    free_from: str,
    *minutes: int,
    copies: int = 1,
    settings: PlannerValues = HOURS,
    dates: Sequence[PlannerDate] = (),
    last_day: str | None = None,
) -> PlanTimes:
    moment = local(free_from)

    return times_from(
        settings,
        dates,
        [one * 60 for one in minutes],
        copies=copies,
        free_from=moment,
        last_day=moment.date() if last_day is None else date.fromisoformat(last_day),
    )


def shown(found: PlanTimes) -> list[tuple[str, str | None]]:
    """Start and take-off of each print, on the clock on the wall."""

    def clock(moment: datetime | None) -> str | None:
        if moment is None:
            return None

        return moment.astimezone(local_timezone()).strftime("%d %b %H:%M")

    return [(str(clock(one.start_at)), clock(one.take_off_at)) for one in found.prints]


# --- Starts and take-offs -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("free_from", "start", "take_off"),
    [
        # Nobody is there before 18:00, and the swap comes first.
        ("2026-01-15T17:40", "15 Jan 18:15", "15 Jan 19:07"),
        # The Two-tone label prints until 19:01.
        ("2026-01-15T19:01", "15 Jan 19:16", "15 Jan 20:08"),
        # The swap no longer fits before 23:00. The print ends at 08:07, after the morning hours.
        ("2026-01-15T22:46", "16 Jan 07:15", "16 Jan 18:00"),
        # It just fits, and the print ends while you sleep.
        ("2026-01-15T22:45", "15 Jan 23:00", "16 Jan 07:00"),
    ],
)
def test_a_print_starts_after_the_first_whole_swap(
    free_from: str, start: str, take_off: str
) -> None:
    found = times(free_from, 52)

    assert shown(found) == [(start, take_off)]
    assert found.limited is None


def test_the_second_copy_starts_after_one_swap() -> None:
    found = times("2026-01-15T17:40", 52, copies=2)

    assert shown(found) == [("15 Jan 18:15", "15 Jan 19:07"), ("15 Jan 19:22", "15 Jan 20:14")]
    assert [one.copy for one in found.prints] == [1, 2]


def test_plates_follow_each_other_set_by_set() -> None:
    found = times("2026-01-15T17:40", 30, 60, copies=2)

    assert [(one.copy, one.plate) for one in found.prints] == [(1, 0), (1, 1), (2, 0), (2, 1)]
    assert [start for start, _ in shown(found)] == [
        "15 Jan 18:15",
        "15 Jan 19:00",
        "15 Jan 20:15",
        "15 Jan 21:00",
    ]


def test_hours_that_touch_count_as_one() -> None:
    touching = replace(
        HOURS, weekday_hours=(HourLine("18:00", "20:00"), HourLine("20:00", "23:00"))
    )

    assert shown(times("2026-01-15T19:55", 30, settings=touching))[0][0] == "15 Jan 20:10"


# --- Sleep and clock changes ----------------------------------------------------------------------


def test_without_overnight_prints_a_print_waits_until_it_ends_before_the_night() -> None:
    by_day = replace(HOURS, prints_may_run_overnight=False)

    # Three hours from 20:15 would end at 23:15.
    assert shown(times("2026-01-15T20:00", 180, settings=by_day)) == [
        ("16 Jan 07:15", "16 Jan 18:00")
    ]
    # Longer than the time between two nights less a swap: 15 h 45 min.
    never = times("2026-01-15T20:00", 946, settings=by_day)
    assert (never.prints, never.limited) == ((), TimesLimit.NONE_WITHIN_7_DAYS)


@pytest.mark.parametrize(
    ("evening", "ends"),
    [
        # The clock skips an hour in this night: 10 h of printing end at 09:00.
        ("2026-03-28T21:45", "29 Mar 09:00"),
        # And repeats one here: they end at 07:00, before the hours of Sunday.
        ("2026-10-24T21:45", "25 Oct 07:00"),
    ],
)
def test_a_print_through_a_clock_change_takes_as_long_as_ever(evening: str, ends: str) -> None:
    found = times(evening, 600)
    [only] = found.prints

    assert only.ends_at - only.start_at == timedelta(hours=10)
    assert only.ends_at.astimezone(local_timezone()).strftime("%d %b %H:%M") == ends
    assert shown(found)[0][1] == f"{ends[:6]} 09:00"


# --- Dates ----------------------------------------------------------------------------------------


def test_away_for_part_of_a_day_cuts_only_that_part() -> None:
    # D9, criterion 11: no swap in that time, and the weekly hours count again at 20:00.
    dates = [away(*WEEKEND_AWAY)]

    assert shown(times("2026-01-23T22:50", 60, dates=dates)) == [("25 Jan 20:15", "25 Jan 21:15")]


def test_away_after_midnight_cuts_the_evening_before() -> None:
    late = replace(
        HOURS,
        weekday_hours=(HourLine("18:00", "02:00"),),
        sleep_hours=HourLine("03:00", "07:00"),
    )
    dates = [away("2026-01-16", "00:30", "2026-01-16", "01:00")]

    # Not from 00:20 to 00:35, but once you are back.
    assert shown(times("2026-01-16T00:20", 30, settings=late, dates=dates)) == [
        ("16 Jan 01:15", "16 Jan 01:45")
    ]


def test_a_day_at_home_replaces_the_hours_of_that_day() -> None:
    home = replace(
        away("2026-01-16", "10:00", "2026-01-16", "16:00"),
        kind=DateKind.HOME,
    )

    assert shown(times("2026-01-15T23:00", 30, dates=[home])) == [("16 Jan 10:15", "16 Jan 10:45")]


# --- The end of the search ------------------------------------------------------------------------


def test_the_search_ends_seven_days_after_the_last_day() -> None:
    until_22 = [away("2026-01-15", "00:00", "2026-01-22", "20:00")]
    until_23 = [away("2026-01-15", "00:00", "2026-01-23", "06:00")]

    assert shown(times("2026-01-15T12:00", 30, dates=until_22))[0][0] == "22 Jan 20:15"
    assert times("2026-01-15T12:00", 30, dates=until_23).limited is TimesLimit.NONE_WITHIN_7_DAYS
    # An accepted plan that ends later moves the end of the search along (M42.16).
    later = times("2026-01-19T09:49", 30, dates=until_23, last_day="2026-01-19")
    assert shown(later)[0][0] == "23 Jan 07:15"


def test_copies_that_come_too_late_have_no_times() -> None:
    """Prints of 20 hours. The next one would start on Friday 23 January, the eighth day."""
    found = times("2026-01-15T17:40", 20 * 60, copies=20)

    assert shown(found) == [
        # Ends on Friday at 14:15, before the hours of that evening.
        ("15 Jan 18:15", "16 Jan 18:00"),
        # Ends on Saturday at 14:15 and on Sunday at 10:30, while you are there.
        ("16 Jan 18:15", "17 Jan 14:15"),
        ("17 Jan 14:30", "18 Jan 10:30"),
        # Ends on Monday at 06:45, and from then on at 03:15.
        ("18 Jan 10:45", "19 Jan 07:00"),
        ("19 Jan 07:15", "20 Jan 07:00"),
        ("20 Jan 07:15", "21 Jan 07:00"),
        ("21 Jan 07:15", "22 Jan 07:00"),
        ("22 Jan 07:15", "23 Jan 07:00"),
    ]
    assert found.limited is TimesLimit.NONE_WITHIN_7_DAYS


# --- What the app knows now -----------------------------------------------------------------------


def set_hours(session: Session) -> None:
    now = planner.get_preferences(session)
    wanted = replace(now, weekday_hours=HOURS.weekday_hours, weekend_hours=HOURS.weekend_hours)
    planner.save_preferences(session, OWNER, wanted, version=now.version)


def running(session: Session, monkeypatch: pytest.MonkeyPatch, ends: datetime | None) -> Scene:
    """A print on the printer that the app follows."""
    scene = empty_scene(session)
    follow(monkeypatch)
    attempt = scene.start_print("Two-tone label", 1)
    session.get_one(Job, attempt.observed_job_id).expected_finish_at = ends
    seen = local("2026-01-15T18:16")
    monkeypatch.setattr(signals, "utc_now", lambda: seen)
    if ends is not None:
        scene.printer.signals = {"remaining": signal(int((ends - seen).total_seconds()), seen)}

    scene.report_status(PrinterStatus.PRINTING, seen=seen)

    return scene


@pytest.mark.postgres
def test_nobody_set_any_hours(session: Session) -> None:
    assert planner.first_moment(session, [3600], copies=1) == PlanTimes(limited=TimesLimit.NO_HOURS)


@pytest.mark.postgres
def test_an_idle_printer_is_free_now(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    set_hours(session)
    monkeypatch.setattr(stored_dates, "local_now", lambda _: local("2026-01-15T17:40"))

    assert shown(planner.first_moment(session, [52 * 60], copies=1)) == [
        ("15 Jan 18:15", "15 Jan 19:07")
    ]


@pytest.mark.postgres
def test_a_running_print_is_waited_for(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    set_hours(session)
    monkeypatch.setattr(stored_dates, "local_now", lambda _: local("2026-01-15T18:16"))
    running(session, monkeypatch, ends=local("2026-01-15T19:01"))

    assert shown(planner.first_moment(session, [52 * 60], copies=1))[0][0] == "15 Jan 19:16"


@pytest.mark.postgres
def test_a_print_that_runs_past_its_expected_end_gives_no_times(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_hours(session)
    running(session, monkeypatch, ends=local("2026-01-15T19:01"))
    monkeypatch.setattr(stored_dates, "local_now", lambda _: local("2026-01-15T19:01"))

    # At that very moment it can just be done.
    assert shown(planner.first_moment(session, [52 * 60], copies=1))[0][0] == "15 Jan 19:16"

    monkeypatch.setattr(stored_dates, "local_now", lambda _: local("2026-01-15T19:02"))

    assert planner.first_moment(session, [52 * 60], copies=1) == PlanTimes(
        limited=TimesLimit.END_UNKNOWN
    )


@pytest.mark.postgres
@pytest.mark.parametrize("why", ["no_end", "missing_remaining", "paused", "old_status"])
def test_a_print_without_a_known_end_gives_no_times(
    session: Session, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    set_hours(session)
    monkeypatch.setattr(stored_dates, "local_now", lambda _: local("2026-01-15T18:16"))
    ends = None if why == "no_end" else local("2026-01-15T19:01")
    scene = running(session, monkeypatch, ends=ends)
    seen = signals.printer_now(scene.printer)

    if why == "missing_remaining":
        # The stored job still has its earlier ETA, and the printer still reports printing.
        missing = {**signal(None, seen), "reported": SignalState.UNKNOWN}
        scene.printer.signals = {**scene.printer.signals, "remaining": missing}
        session.flush()
    elif why == "paused":
        scene.report_status(PrinterStatus.PAUSED, seen=seen)
    elif why == "old_status":
        scene.report_status(PrinterStatus.PRINTING, seen=seen - timedelta(hours=1))

    assert planner.first_moment(session, [3600], copies=1) == PlanTimes(
        limited=TimesLimit.END_UNKNOWN
    )


@pytest.mark.postgres
def test_a_print_on_a_printer_that_is_not_followed_is_not_waited_for(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_hours(session)
    monkeypatch.setattr(stored_dates, "local_now", lambda _: local("2026-01-15T17:40"))
    running(session, monkeypatch, ends=None)
    monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "false")
    get_settings.cache_clear()

    found = planner.first_moment(session, [3600], copies=1)

    assert shown(found) == [("15 Jan 18:15", "15 Jan 19:15")]
    assert found.limited is None


@pytest.mark.parametrize(("durations", "copies"), [([], 1), ([0], 1), ([60], 0)])
def test_a_question_without_prints_is_a_mistake(durations: list[int], copies: int) -> None:
    with pytest.raises(ValueError, match="known duration"):
        planner.first_moment(None, durations, copies=copies)  # type: ignore[arg-type]
