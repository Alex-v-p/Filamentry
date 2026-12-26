"""The list of the Activity page: groups per local day, and what was written since it was loaded."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import groupby

from sqlalchemy.orm import Session

from filamentry.activity import queries
from filamentry.activity.contracts import ActivityFilter, ActivityGroup
from filamentry.activity.contracts_list import ActivityDay, ActivityDays, NewActivity
from filamentry.activity.entries import entries_of, known_results
from filamentry.activity.queries import GroupPlace, GroupRow
from filamentry.core.clock import local_timezone
from filamentry.core.errors import FieldProblem, InvalidInputError
from filamentry.core.undo import UndoRegistry

# One part of the list (D9, "Loading in parts"). A day that is cut in two goes on in the next part.
DAYS_AT_A_TIME = 7
GROUPS_AT_A_TIME = 100


def groups_of(
    session: Session,
    found: Sequence[GroupRow],
    registry: UndoRegistry | None,
    *,
    steps_limit: int,
) -> list[ActivityGroup]:
    steps = queries.steps_of(session, [group.key for group in found], limit=steps_limit)
    rows = [row for group in found for row in steps[group.key]]
    entries = {entry.id: entry for entry in entries_of(session, rows, registry)}

    return [
        ActivityGroup(
            correlation_id=steps[group.key][0].correlation_id,
            occurred_at=group.last_step_at,
            steps=tuple(entries[row.id] for row in steps[group.key]),
            step_count=group.step_count,
            sample=group.is_sample,
        )
        for group in found
    ]


def list_days(
    session: Session,
    wanted: ActivityFilter,
    registry: UndoRegistry,
    *,
    before: str | None,
    steps_limit: int,
) -> ActivityDays:
    place = None if before is None else _read_place(before)
    # Read before the list, so what is saved in between is new. One gap stays: an entry gets its
    # moment when it is written, not when it is committed. One that was written before ``newest``
    # and is committed after this list was read shows up only when the page is loaded again.
    newest = queries.newest_recorded_at(session)
    known = known_results(session, wanted, registry)
    # One more than fits, to see whether there is more.
    found = queries.groups_before(session, wanted, known, place, limit=GROUPS_AT_A_TIME + 1)
    shown = _newest_days(found[:GROUPS_AT_A_TIME])
    groups = groups_of(session, shown, registry, steps_limit=steps_limit)

    return ActivityDays(
        days=tuple(
            ActivityDay(day, tuple(on_day))
            for day, on_day in groupby(
                groups, lambda group: group.occurred_at.astimezone(local_timezone()).date()
            )
        ),
        older=_write_place(shown[-1]) if len(found) > len(shown) else None,
        totals=queries.totals(session, wanted, known, newest),
    )


def new_groups(
    session: Session,
    wanted: ActivityFilter,
    registry: UndoRegistry,
    *,
    since: datetime | None,
    steps_limit: int,
) -> NewActivity:
    newest = queries.newest_recorded_at(session)
    known = known_results(session, wanted, registry)
    found, count = queries.groups_written_after(
        session, wanted, known, since, limit=GROUPS_AT_A_TIME
    )

    return NewActivity(
        groups=tuple(groups_of(session, found, registry, steps_limit=steps_limit)),
        count=count,
        totals=queries.totals(session, wanted, known, newest),
    )


def _newest_days(groups: Sequence[GroupRow]) -> list[GroupRow]:
    """Those of the 7 calendar days that end with the day of the first one."""
    if not groups:
        return []

    timezone = local_timezone()
    first_day = groups[0].last_step_at.astimezone(timezone).date() - timedelta(
        days=DAYS_AT_A_TIME - 1
    )

    return [one for one in groups if one.last_step_at.astimezone(timezone).date() >= first_day]


# --- Where the next part begins -------------------------------------------------------------------


def _write_place(group: GroupRow) -> str:
    return f"{group.last_step_at.isoformat().replace('+00:00', 'Z')}~{group.key}"


def _read_place(written: str) -> GroupPlace:
    moment, _, key = written.partition("~")

    try:
        last_step_at = datetime.fromisoformat(moment)
    except ValueError:
        last_step_at = None

    if last_step_at is None or last_step_at.tzinfo is None or not key:
        raise InvalidInputError(
            "This part of the history can't be found. Load the page again.",
            errors=[FieldProblem(field="before", message="Not a place in the list")],
        )

    return GroupPlace(last_step_at, key)
