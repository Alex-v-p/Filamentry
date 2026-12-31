"""When the owner can act and when they sleep, in local time. Import these from ``types.py``."""

from dataclasses import dataclass
from datetime import date, time
from enum import StrEnum


@dataclass(frozen=True)
class TimeSpan:
    """Local wall-clock time. An end at or before the start is on the next day."""

    start: time
    end: time


@dataclass(frozen=True)
class WeeklyWindow:
    weekday: int  # 0 is Monday
    span: TimeSpan


class DayKind(StrEnum):
    AWAY = "away"
    HOME = "home"  # available whenever awake
    CUSTOM = "custom"


@dataclass(frozen=True)
class DayException:
    """Replaces the weekly windows that start on one local day."""

    day: date
    kind: DayKind
    windows: tuple[TimeSpan, ...] = ()


@dataclass(frozen=True)
class SleepHours:
    span: TimeSpan


@dataclass(frozen=True)
class OperatorHours:
    timezone: str
    weekly: tuple[WeeklyWindow, ...]
    exceptions: tuple[DayException, ...] = ()
    sleep: SleepHours | None = None
