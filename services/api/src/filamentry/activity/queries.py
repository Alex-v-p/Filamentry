"""Turning a filter into conditions, and the pages of entries and groups."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, String, case, cast, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from filamentry.activity.contracts import (
    TOPIC_KINDS,
    ActivityFilter,
    ActivityResult,
    ActivityTopic,
)
from filamentry.activity.models import ActivityRecord
from filamentry.activity.undo import is_corrected, is_undone

# Entries without a correlation ID stand alone.
_GROUP_KEY = func.coalesce(ActivityRecord.correlation_id, cast(ActivityRecord.id, String))


def _about(topic: ActivityTopic) -> ColumnElement[bool]:
    if topic in TOPIC_KINDS:
        return ActivityRecord.target_type.in_(TOPIC_KINDS[topic])

    # Settings holds what no other topic claims, so a new kind is never unfindable.
    return ActivityRecord.target_type.not_in(frozenset().union(*TOPIC_KINDS.values()))


def _belongs_to(item_id: UUID) -> ColumnElement[bool]:
    return ActivityRecord.items.contains([{"id": str(item_id)}])


def _mentions(words: str) -> ColumnElement[bool]:
    item = func.jsonb_array_elements(ActivityRecord.items, type_=JSONB).column_valued("item")

    # autoescape: % and _ typed by the owner are ordinary characters.
    in_an_item = (
        select(item)
        .where(
            or_(
                item["name"].astext.icontains(words, autoescape=True),
                item["code"].astext.icontains(words, autoescape=True),
            )
        )
        .correlate(ActivityRecord)
        .exists()
    )

    return or_(
        ActivityRecord.summary.icontains(words, autoescape=True),
        ActivityRecord.target_label.icontains(words, autoescape=True),
        in_an_item,
    )


def _result() -> ColumnElement[str]:
    return case(
        (is_undone(ActivityRecord), ActivityResult.UNDONE.value),
        (is_corrected(ActivityRecord), ActivityResult.CORRECTED.value),
        else_=ActivityRecord.outcome,
    )


def _conditions(wanted: ActivityFilter) -> list[ColumnElement[bool]]:
    """One condition per field that has a choice; the choices inside a field are joined by or."""
    conditions: list[ColumnElement[bool]] = []

    if wanted.actor_types:
        conditions.append(ActivityRecord.actor_type.in_(wanted.actor_types))

    if wanted.actions:
        conditions.append(ActivityRecord.action.in_(wanted.actions))

    if wanted.topics:
        conditions.append(or_(*(_about(topic) for topic in wanted.topics)))

    if wanted.target_types:
        conditions.append(ActivityRecord.target_type.in_(wanted.target_types))

    if wanted.item_ids:
        conditions.append(or_(*(_belongs_to(item_id) for item_id in wanted.item_ids)))

    if wanted.results:
        conditions.append(_result().in_([result.value for result in wanted.results]))

    if wanted.correlation_ids:
        conditions.append(
            ActivityRecord.correlation_id.in_([str(one) for one in wanted.correlation_ids])
        )

    if wanted.since is not None:
        conditions.append(ActivityRecord.occurred_at >= wanted.since)

    if wanted.until is not None:
        conditions.append(ActivityRecord.occurred_at < wanted.until)

    if wanted.text:
        conditions.append(_mentions(wanted.text))

    return conditions


def page_of_entries(
    session: Session, wanted: ActivityFilter, *, limit: int, offset: int
) -> tuple[Sequence[ActivityRecord], int]:
    conditions = _conditions(wanted)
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


def page_of_groups(
    session: Session, wanted: ActivityFilter, *, limit: int, offset: int, steps_limit: int
) -> tuple[list[tuple[int, list[ActivityRecord], datetime]], int]:
    """Step count, first steps and time of the last step of each group with at least one match.

    The newest group comes first; a group is as new as its last step, also when that step itself
    does not match.
    """
    matching = select(_GROUP_KEY).where(*_conditions(wanted)).distinct().subquery()
    total = session.execute(select(func.count()).select_from(matching)).scalar_one()

    last_step_at = func.max(ActivityRecord.occurred_at)
    groups = session.execute(
        select(_GROUP_KEY, func.count(), last_step_at)
        .where(_GROUP_KEY.in_(select(matching)))
        .group_by(_GROUP_KEY)
        .order_by(last_step_at.desc(), _GROUP_KEY.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    position = func.row_number().over(
        partition_by=_GROUP_KEY, order_by=(ActivityRecord.occurred_at, ActivityRecord.id)
    )
    numbered = (
        select(ActivityRecord.id, _GROUP_KEY.label("group_key"), position.label("position"))
        .where(_GROUP_KEY.in_([key for key, _, _ in groups]))
        .subquery()
    )
    steps: dict[str, list[ActivityRecord]] = defaultdict(list)

    for key, row in session.execute(
        select(numbered.c.group_key, ActivityRecord)
        .join(numbered, numbered.c.id == ActivityRecord.id)
        .where(numbered.c.position <= steps_limit)
        .order_by(numbered.c.position)
    ):
        steps[key].append(row)

    return [(count, steps[key], last) for key, count, last in groups], total
