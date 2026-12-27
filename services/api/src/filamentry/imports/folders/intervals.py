"""When a folder is checked again."""

from datetime import datetime, timedelta

from filamentry.core.clock import local_timezone
from filamentry.imports.folders.schemas import CheckInterval

DAILY_HOUR = 3
_EVERY = {
    CheckInterval.TEN_MINUTES: timedelta(minutes=10),
    CheckInterval.THIRTY_MINUTES: timedelta(minutes=30),
    CheckInterval.HOUR: timedelta(hours=1),
}


def next_check(interval: CheckInterval, after: datetime) -> datetime:
    """Aware UTC. "Once a day" is at 03:00 on the clock of the owner, also around a change of it."""
    if interval is not CheckInterval.DAY:
        return after + _EVERY[interval]

    local = after.astimezone(local_timezone())
    at_three = local.replace(hour=DAILY_HOUR, minute=0, second=0, microsecond=0, fold=0)

    if at_three.astimezone(after.tzinfo) <= after:
        at_three = (at_three + timedelta(days=1)).replace(hour=DAILY_HOUR)

    return at_three.astimezone(after.tzinfo)
