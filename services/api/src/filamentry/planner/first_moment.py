"""When a print could start and come off the bed, without calculating a plan.

It goes by the engine's calendar and the same swap rule as a plan (docs/design/D5.md, "Rules"): the
whole swap fits inside one line of hours, and the print starts at the end of it.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from math import ceil

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.clock import local_timezone
from filamentry.planner import preferences, stored_dates
from filamentry.planner.contracts import (
    DateKind,
    HourLine,
    PlannerDate,
    PlannerValues,
    PlanTimes,
    PrintTimes,
    TimesLimit,
)
from filamentry.planner.engine.calendar import Calendar, to_instant, to_seconds
from filamentry.planner.engine.types import (
    DayException,
    DayKind,
    OperatorHours,
    SleepHours,
    TimeSpan,
)
from filamentry.planner.models import DateRow
from filamentry.planner.setting_rules import has_swap_hours
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintEnd

SEARCH_DAYS = 7
# A print that starts on the last day is taken off later, and the owner can be away then.
_DAYS_TO_TAKE_OFF = 14
_DAY_S = 24 * 60 * 60


def first_moment(session: Session, durations_s: Sequence[int], *, copies: int) -> PlanTimes:
    """The first free moments for these plates, printed one after the other, ``copies`` times."""
    if copies < 1 or not durations_s or min(durations_s) <= 0:
        raise ValueError("Times need at least one copy and plates with a known duration.")

    settings = preferences.get_preferences(session)

    if not has_swap_hours(settings):
        return PlanTimes(limited=TimesLimit.NO_HOURS)

    now = stored_dates.local_now(session)
    free_from = _bed_is_free_from(session, now)

    if free_from is None:
        return PlanTimes(limited=TimesLimit.END_UNKNOWN)

    # There are no accepted plans yet. With one, its last print and its last day come in here.
    return times_from(
        settings,
        _dates_from(session, now.date()),
        durations_s,
        copies=copies,
        free_from=free_from,
        last_day=now.date(),
    )


def _bed_is_free_from(session: Session, now: datetime) -> datetime | None:
    """Now, or the end of the print on the followed printer. None: that end isn't known."""
    source = printer.source_state(session)
    running = [
        one for one in printer.active_attempts(session) if one.printer_id == source.printer_id
    ]

    if not running:
        return now

    # Paused, preparing or without a fresh status: the last reported end says nothing then.
    without_end = {
        one.attempt_id for one in printer.unsettled_prints(session) if one.end is PrintEnd.NOT_KNOWN
    }
    free_from = now

    for one in running:
        ends_at = one.expected_finish_at

        # It still prints after its expected end, so nobody knows the end any more.
        if ends_at is None or ends_at < now or one.attempt_id in without_end:
            return None

        free_from = max(free_from, ends_at)

    return free_from


def _dates_from(session: Session, today: date) -> list[PlannerDate]:
    """Yesterday counts too: hours that began then can run past midnight."""
    rows = session.scalars(
        select(DateRow).where(DateRow.last_day >= today - timedelta(days=1)).order_by(DateRow.id)
    )

    return [stored_dates.date_of(row) for row in rows]


# --- Working it out -------------------------------------------------------------------------------


def times_from(
    settings: PlannerValues,
    dates: Sequence[PlannerDate],
    durations_s: Sequence[int],
    *,
    copies: int,
    free_from: datetime,
    last_day: date,
) -> PlanTimes:
    """The times on a bed that is free from ``free_from``, apart from the swap.

    Starts are looked for until 7 days after ``last_day``: the last day of the accepted plan, or
    today without one.
    """
    zone = local_timezone()
    first_day = free_from.astimezone(zone).date()
    last_start_day = last_day + timedelta(days=SEARCH_DAYS)
    search_ends = to_seconds(
        datetime.combine(last_start_day + timedelta(days=1), time.min, tzinfo=zone)
    )
    longest_print = timedelta(days=ceil(max(durations_s) / _DAY_S))
    last_calendar_day = last_start_day + longest_print + timedelta(days=_DAYS_TO_TAKE_OFF)
    day_count = max((last_calendar_day - first_day).days, 0) + 1

    calendar = Calendar(operator_hours(settings, dates, first_day, day_count), first_day, day_count)
    prints: list[PrintTimes] = []
    ready = to_seconds(free_from.astimezone(UTC))

    for copy in range(1, copies + 1):
        for plate, duration_s in enumerate(durations_s):
            start = calendar.first_start(
                calendar.attended,
                ready=ready,
                lead=settings.swap_time_s,
                duration=duration_s,
                awake=not settings.prints_may_run_overnight,
            )

            if start is None or start >= search_ends:
                return PlanTimes(tuple(prints), TimesLimit.NONE_WITHIN_7_DAYS)

            end = start + duration_s
            take_off = calendar.attended.fit(end, settings.swap_time_s)
            prints.append(
                PrintTimes(
                    copy=copy,
                    plate=plate,
                    start_at=to_instant(start),
                    ends_at=to_instant(end),
                    take_off_at=None if take_off is None else to_instant(take_off.begin),
                )
            )
            ready = end

    return PlanTimes(tuple(prints))


# --- The owner's hours for the engine -------------------------------------------------------------


def operator_hours(
    settings: PlannerValues, dates: Sequence[PlannerDate], first_day: date, day_count: int
) -> OperatorHours:
    """The hours of these days, with the days away cut out.

    The engine only knows whole days away, while the owner leaves and returns at a time of day. So
    every day is given with its own hours. The day before the first one is there too, because its
    evening can run past midnight.
    """
    days = [first_day + timedelta(days=offset) for offset in range(-1, day_count)]
    windows: dict[date, list[TimeSpan]] = {day: [] for day in days}

    for day in days:
        for line in _lines_on(day, settings, dates):
            for begin, end in _without_days_away(_stretch(day, line), dates):
                # What is left of an evening can begin after midnight.
                span = TimeSpan(begin.time(), end.time())
                windows.setdefault(begin.date(), []).append(span)

    sleep = settings.sleep_hours

    return OperatorHours(
        timezone=local_timezone().key,
        weekly=(),
        exceptions=tuple(
            DayException(day, DayKind.CUSTOM, tuple(spans)) for day, spans in windows.items()
        ),
        sleep=SleepHours(TimeSpan(_clock(sleep.start), _clock(sleep.end))),
    )


def _lines_on(
    day: date, settings: PlannerValues, dates: Sequence[PlannerDate]
) -> Sequence[HourLine]:
    for one in dates:
        if one.kind is DateKind.HOME and one.first_day <= day <= one.last_day:
            return (HourLine(one.from_time, one.until_time),)

    is_weekend = day.weekday() >= 5

    return (settings.weekend_hours if is_weekend else settings.weekday_hours) or ()


# Local times without a zone. The calendar turns them into instants.
type _Stretch = tuple[datetime, datetime]


def _stretch(day: date, line: HourLine) -> _Stretch:
    begin = datetime.combine(day, _clock(line.start))
    end = datetime.combine(day, _clock(line.end))

    return begin, end if end > begin else end + timedelta(days=1)


def _without_days_away(stretch: _Stretch, dates: Sequence[PlannerDate]) -> list[_Stretch]:
    left = [stretch]

    for away in dates:
        if away.kind is not DateKind.AWAY:
            continue

        leaves = _moment(away.first_day, away.from_time)
        returns = _moment(away.last_day, away.until_time)
        before = [(begin, min(end, leaves)) for begin, end in left if begin < leaves]
        after = [(max(begin, returns), end) for begin, end in left if end > returns]
        left = before + after

    return left


def _moment(day: date, clock_time: str) -> datetime:
    midnight = datetime.combine(day, _clock(clock_time))

    return midnight + timedelta(days=1) if clock_time == _END_OF_DAY else midnight


_END_OF_DAY = "24:00"


def _clock(clock_time: str) -> time:
    return time.min if clock_time == _END_OF_DAY else time.fromisoformat(clock_time)
