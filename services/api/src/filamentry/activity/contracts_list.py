"""The list of the Activity page: its parts, totals and the things it can be searched for."""

from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from filamentry.activity.contracts import ActivityGroup


@dataclass(frozen=True)
class ActivityDay:
    """The groups whose last step was on this day in the time zone of the app, newest first."""

    day: date
    groups: tuple[ActivityGroup, ...]


@dataclass(frozen=True)
class ActivityTotals:
    """About everything that matches a filter; a group counts as one.

    ``newest_recorded_at`` is what ``service.new_groups`` takes to find what was written since.
    """

    total: int
    sample_total: int
    oldest_at: datetime | None
    newest_recorded_at: datetime | None


@dataclass(frozen=True)
class ActivityDays:
    """``older`` is where the next part begins. None: this is everything."""

    days: tuple[ActivityDay, ...]
    older: str | None
    totals: ActivityTotals


@dataclass(frozen=True)
class NewActivity:
    """Groups with a step that was written since, the newest first. ``count`` is all of them."""

    groups: tuple[ActivityGroup, ...]
    count: int
    totals: ActivityTotals


@dataclass(frozen=True)
class KnownItem:
    """Something that the history mentions, by its newest name.

    ``is_demo`` is None when nobody can tell (any more).
    """

    kind: str
    id: UUID
    name: str
    code: str | None
    is_gone: bool
    is_demo: bool | None
