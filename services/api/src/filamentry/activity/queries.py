"""The pages of entries and groups that match a filter, and counting them."""

from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from sqlalchemy import Select, String, Subquery, cast, func, literal, select, tuple_
from sqlalchemy.orm import Session

from filamentry.activity.contracts import ActivityFilter, ActorType
from filamentry.activity.contracts_list import ActivityTotals
from filamentry.activity.filtering import KnownResults, conditions_of
from filamentry.activity.models import ActivityRecord

# Entries without a correlation ID stand alone.
_GROUP_KEY = func.coalesce(ActivityRecord.correlation_id, cast(ActivityRecord.id, String))

# --- Entries --------------------------------------------------------------------------------------


def page_of_entries(
    session: Session, wanted: ActivityFilter, known: KnownResults, *, limit: int, offset: int
) -> tuple[Sequence[ActivityRecord], int]:
    conditions = conditions_of(wanted, known)
    total = session.execute(
        select(func.count()).select_from(ActivityRecord).where(*conditions)
    ).scalar_one()
    rows = session.scalars(
        select(ActivityRecord)
        .where(*conditions)
        .order_by(ActivityRecord.occurred_at.desc(), ActivityRecord.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    return rows, total


# --- Groups ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class GroupRow:
    """A group is as new as its last step, also when that step itself doesn't match the filter."""

    key: str
    step_count: int
    last_step_at: datetime
    is_sample: bool


@dataclass(frozen=True)
class GroupPlace:
    """Where a group stands in the list, newest first. The key decides between equal times."""

    last_step_at: datetime
    key: str


def _matching_groups(wanted: ActivityFilter, known: KnownResults) -> Subquery:
    """The groups with at least one step that matches everything."""
    matching = select(_GROUP_KEY).where(*conditions_of(wanted, known))

    return (
        select(
            _GROUP_KEY.label("key"),
            func.count().label("step_count"),
            func.max(ActivityRecord.occurred_at).label("last_step_at"),
            func.max(ActivityRecord.recorded_at).label("last_recorded_at"),
            func.bool_or(ActivityRecord.sample).label("is_sample"),
        )
        .where(_GROUP_KEY.in_(matching))
        .group_by(_GROUP_KEY)
        .subquery()
    )


def _read_groups(session: Session, groups: Subquery, query: Select[tuple[()]]) -> list[GroupRow]:
    """``query`` says which of the ``groups``."""
    columns = groups.c
    rows = session.execute(
        query.add_columns(
            columns.key, columns.step_count, columns.last_step_at, columns.is_sample
        ).order_by(columns.last_step_at.desc(), columns.key.desc())
    )

    return [GroupRow(*row) for row in rows]


def page_of_groups(
    session: Session, wanted: ActivityFilter, known: KnownResults, *, limit: int, offset: int
) -> tuple[list[GroupRow], int]:
    """The newest groups first, and how many match in total."""
    groups = _matching_groups(wanted, known)
    total = session.execute(select(func.count()).select_from(groups)).scalar_one()

    return _read_groups(session, groups, select().limit(limit).offset(offset)), total


def groups_before(
    session: Session,
    wanted: ActivityFilter,
    known: KnownResults,
    before: GroupPlace | None,
    *,
    limit: int,
) -> list[GroupRow]:
    """The newest groups below this place in the list, or from the top."""
    groups = _matching_groups(wanted, known)
    query = select().limit(limit)

    if before is not None:
        query = query.where(
            tuple_(groups.c.last_step_at, groups.c.key)
            < tuple_(literal(before.last_step_at), literal(before.key))
        )

    return _read_groups(session, groups, query)


def groups_written_after(
    session: Session,
    wanted: ActivityFilter,
    known: KnownResults,
    since: datetime | None,
    *,
    limit: int,
) -> tuple[list[GroupRow], int]:
    """Groups with a step that was written later, by the real clock, and how many there are."""
    groups = _matching_groups(wanted, known)
    is_new = groups.c.last_recorded_at > since if since is not None else literal(value=True)
    count = session.execute(select(func.count()).select_from(groups).where(is_new)).scalar_one()

    return _read_groups(session, groups, select().where(is_new).limit(limit)), count


def newest_recorded_at(session: Session) -> datetime | None:
    return session.scalar(select(func.max(ActivityRecord.recorded_at)))


def totals(
    session: Session, wanted: ActivityFilter, known: KnownResults, newest: datetime | None
) -> ActivityTotals:
    groups = _matching_groups(wanted, known)
    total, sample_total, oldest_at = session.execute(
        select(
            func.count(),
            func.count().filter(groups.c.is_sample),
            func.min(groups.c.last_step_at),
        )
    ).one()

    return ActivityTotals(total, sample_total, oldest_at, newest)


def steps_of(
    session: Session, keys: Collection[str], *, limit: int
) -> dict[str, list[ActivityRecord]]:
    """The first steps of each group, oldest first."""
    position = func.row_number().over(
        partition_by=_GROUP_KEY, order_by=(ActivityRecord.occurred_at, ActivityRecord.id)
    )
    numbered = (
        select(ActivityRecord.id, _GROUP_KEY.label("group_key"), position.label("position"))
        .where(_GROUP_KEY.in_(keys))
        .subquery()
    )
    steps: dict[str, list[ActivityRecord]] = defaultdict(list)

    for key, row in session.execute(
        select(numbered.c.group_key, ActivityRecord)
        .join(numbered, numbered.c.id == ActivityRecord.id)
        .where(numbered.c.position <= limit)
        .order_by(numbered.c.position)
    ):
        steps[key].append(row)

    return steps


def groups_per_actor(
    session: Session, wanted: ActivityFilter, known: KnownResults
) -> dict[ActorType, int]:
    """How many groups each choice of "Who" would show, with the other filters applied."""
    counts = session.execute(
        select(ActivityRecord.actor_type, func.count(_GROUP_KEY.distinct()))
        .where(*conditions_of(replace(wanted, actor_types=()), known))
        .group_by(ActivityRecord.actor_type)
    )

    return {ActorType(actor_type): count for actor_type, count in counts}
