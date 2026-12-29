"""The owner's hours as real instants.

Windows and sleep are written in local time and turned into seconds since the epoch here, once.
All arithmetic after that is on elapsed seconds, so a clock change needs no special case.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo

from filamentry.planner.engine.types import DayKind, OperatorHours, TimeSpan


def to_seconds(instant: datetime) -> int:
    """Whole seconds. A fraction rounds up, so nothing is ever planned before an instant."""
    if instant.tzinfo is None:
        raise ValueError("an instant needs a timezone")

    whole = instant.replace(microsecond=0)

    return int(whole.timestamp()) + (1 if instant.microsecond else 0)


def to_instant(seconds: int) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


class Span(NamedTuple):
    begin: int
    end: int


class Block(NamedTuple):
    """Attended work, and the operator window it lies in."""

    begin: int
    end: int
    window: int


class Segment(NamedTuple):
    """A stretch in which the owner may act; ``window`` is the operator window it belongs to."""

    begin: int
    end: int
    window: int


class AttendedHours:
    """When the owner may act: all operator windows, or only their waking part."""

    def __init__(self, segments: tuple[Segment, ...]) -> None:
        self.segments = segments
        self._fits: dict[tuple[int, int], Block | None] = {}
        self._ends = [segment.end for segment in segments]
        self._windows = [segment.window for segment in segments]

    @property
    def longest(self) -> int:
        return max((segment.end - segment.begin for segment in self.segments), default=0)

    def index_at(self, instant: int) -> int:
        """The first segment that has not ended before ``instant``."""
        return bisect_left(self._ends, instant)

    def in_window(self, window: int) -> tuple[Segment, ...]:
        first = bisect_left(self._windows, window)
        last = bisect_right(self._windows, window)

        return self.segments[first:last]

    def fit(self, ready: int, length: int) -> Block | None:
        """The earliest attended block of this length."""
        key = (ready, length)
        if key not in self._fits:
            if len(self._fits) >= 8192:
                self._fits.clear()
            self._fits[key] = self._find_fit(ready, length)

        return self._fits[key]

    def _find_fit(self, ready: int, length: int) -> Block | None:
        for index in range(self.index_at(ready), len(self.segments)):
            segment = self.segments[index]
            begin = max(segment.begin, ready)

            if begin + length <= segment.end:
                return Block(begin, begin + length, segment.window)

        return None

    def fit_in_window(self, window: int, ready: int, length: int) -> Block | None:
        for segment in self.in_window(window):
            begin = max(segment.begin, ready)

            if begin + length <= segment.end:
                return Block(begin, begin + length, window)

        return None

    def contains(self, begin: int, end: int) -> bool:
        index = self.index_at(end)

        return index < len(self.segments) and self.segments[index].begin <= begin


class Calendar:
    def __init__(self, hours: OperatorHours, first_day: date, day_count: int) -> None:
        zone = ZoneInfo(hours.timezone)
        days = [first_day + timedelta(days=offset) for offset in range(day_count)]

        self.sleeps = _merged(_sleep_spans(hours, days, zone))
        self.windows = _merged(_window_spans(hours, days, zone))
        self.horizon_end = _at(days[-1] + timedelta(days=1), TimeSpan(_MIDNIGHT, _MIDNIGHT), zone)[
            0
        ]
        self._window_ends = [window.end for window in self.windows]
        self._sleep_ends = [sleep.end for sleep in self.sleeps]

        self.attended = AttendedHours(
            tuple(Segment(*window, index) for index, window in enumerate(self.windows))
        )
        self.awake = AttendedHours(tuple(self._awake_segments()))

    def attended_hours(self, *, no_overnight_swaps: bool) -> AttendedHours:
        return self.awake if no_overnight_swaps else self.attended

    def window_at(self, instant: int) -> int | None:
        index = bisect_left(self._window_ends, instant)

        if index < len(self.windows) and self.windows[index].begin <= instant:
            return index

        return None

    def sleep_during(self, begin: int, end: int) -> Span | None:
        """The first sleep that overlaps a print. Touching it is fine."""
        index = bisect_right(self._sleep_ends, begin)

        if index < len(self.sleeps) and self.sleeps[index].begin < end:
            return self.sleeps[index]

        return None

    def sleep_at(self, instant: int) -> Span | None:
        """The sleep an instant falls in. Its first and last moment count as awake."""
        index = bisect_right(self._sleep_ends, instant)

        if index < len(self.sleeps) and self.sleeps[index].begin < instant:
            return self.sleeps[index]

        return None

    def settle(
        self, earliest: int, latest: int, duration: int, *, awake: bool, by_day: bool
    ) -> int | None:
        """The first moment to start a print. ``awake``: no sleep during the whole print.
        ``by_day``: no sleep when it ends."""
        start = earliest

        while start <= latest:
            during = self.sleep_during(start, start + duration) if awake else None

            if during is not None:
                start = during.end
                continue

            at_the_end = self.sleep_at(start + duration) if by_day else None

            if at_the_end is not None:
                start = at_the_end.end - duration
                continue

            return start

        return None

    def first_start(
        self,
        hours: AttendedHours,
        *,
        ready: int,
        lead: int,
        duration: int,
        not_before: int = 0,
        awake: bool = False,
        by_day: bool = False,
    ) -> int | None:
        """The first start in these hours, with ``lead`` seconds of loading in the same window."""
        for segment in hours.segments[hours.index_at(ready) :]:
            earliest = max(max(segment.begin, ready) + lead, not_before)
            start = self.settle(earliest, segment.end, duration, awake=awake, by_day=by_day)

            if start is not None:
                return start

        return None

    def longest_awake_print(self, hours: AttendedHours, lead: int) -> int:
        """The longest print that can start in these hours, after ``lead`` seconds of work in the
        same stretch, and end before the next sleep."""
        longest = 0

        for segment in hours.segments:
            earliest = segment.begin + lead

            if earliest > segment.end:
                continue

            first = bisect_left(self._sleep_ends, earliest)
            last = bisect_right(self._sleep_ends, segment.end)

            for start in [earliest, *self._sleep_ends[first:last]]:
                following = bisect_right(self._sleep_ends, start)

                # Negative when the start itself falls in that sleep.
                if following < len(self.sleeps):
                    longest = max(longest, self.sleeps[following].begin - start)

        return longest

    def _awake_segments(self) -> Iterator[Segment]:
        for index, window in enumerate(self.windows):
            begin = window.begin

            while begin <= window.end:
                sleep = self.sleep_during(begin, window.end)

                if sleep is None:
                    yield Segment(begin, window.end, index)
                    break

                if sleep.begin > begin:
                    yield Segment(begin, sleep.begin, index)

                begin = sleep.end


_MIDNIGHT = datetime.min.time()


def _at(day: date, span: TimeSpan, zone: ZoneInfo) -> Span:
    """In the repeated hour of autumn a span starts at the first and ends at the second pass."""
    end_day = day + timedelta(days=1) if span.end <= span.start else day

    begin = datetime.combine(day, span.start, tzinfo=zone).replace(fold=0)
    end = datetime.combine(end_day, span.end, tzinfo=zone).replace(fold=1)

    return Span(int(begin.timestamp()), int(end.timestamp()))


def _sleep_spans(hours: OperatorHours, days: list[date], zone: ZoneInfo) -> list[Span]:
    if hours.sleep is None:
        return []

    # The day before the first one: its night can reach into the plan.
    nights = [days[0] - timedelta(days=1), *days]

    return [_at(day, hours.sleep.span, zone) for day in nights]


def _window_spans(hours: OperatorHours, days: list[date], zone: ZoneInfo) -> list[Span]:
    exceptions = {exception.day: exception for exception in hours.exceptions}
    spans: list[Span] = []

    for day in [days[0] - timedelta(days=1), *days]:
        exception = exceptions.get(day)

        if exception is None:
            local = [item.span for item in hours.weekly if item.weekday == day.weekday()]
        elif exception.kind is DayKind.AWAY:
            local = []
        elif exception.kind is DayKind.HOME:
            local = [_waking_day(hours)]
        else:
            local = list(exception.windows)

        spans.extend(_at(day, span, zone) for span in local)

    return spans


def _waking_day(hours: OperatorHours) -> TimeSpan:
    if hours.sleep is None:
        return TimeSpan(_MIDNIGHT, _MIDNIGHT)

    return TimeSpan(hours.sleep.span.end, hours.sleep.span.start)


def _merged(spans: list[Span]) -> tuple[Span, ...]:
    """Overlapping and touching spans become one: around midnight the owner does not leave."""
    merged: list[Span] = []

    for span in sorted(spans):
        if span.end <= span.begin:
            continue

        if merged and span.begin <= merged[-1].end:
            merged[-1] = Span(merged[-1].begin, max(merged[-1].end, span.end))
        else:
            merged.append(span)

    return tuple(merged)
