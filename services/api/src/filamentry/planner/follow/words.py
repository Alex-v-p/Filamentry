"""Moments, lengths and lists in the sentences of the planner."""

from collections.abc import Sequence
from datetime import datetime

from filamentry.core.clock import local_timezone

_HOUR_S = 60 * 60


def day_and_time(moment: datetime) -> str:
    """``Friday at 07:00``, on the owner's clock."""
    return f"{moment.astimezone(local_timezone()):%A at %H:%M}"


def clock_time(moment: datetime) -> str:
    return f"{moment.astimezone(local_timezone()):%H:%M}"


def length(seconds: int) -> str:
    """``34 min``, ``11 h`` or ``2 h 49 min``. Whole minutes, rounded."""
    hours, minutes = divmod(round(seconds / 60), 60)

    if hours == 0:
        return f"{minutes} min"

    return f"{hours} h" if minutes == 0 else f"{hours} h {minutes} min"


def listed(names: Sequence[str]) -> str:
    """``Frame``, ``Frame and Lower panel``, ``Frame, Lower panel and Upper panel``."""
    if len(names) < 2:
        return "".join(names)

    return f"{', '.join(names[:-1])} and {names[-1]}"
