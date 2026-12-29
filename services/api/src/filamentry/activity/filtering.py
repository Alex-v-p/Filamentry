"""Turning a filter into conditions on single entries."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from uuid import UUID

from sqlalchemy import ARRAY, ColumnElement, Uuid, any_, case, func, literal, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from filamentry.activity.contracts import (
    ActivityFilter,
    ActivityOutcome,
    ActivityResult,
    ActivityTopic,
)
from filamentry.activity.models import ActivityRecord
from filamentry.activity.topics import topic_column
from filamentry.activity.undo import is_corrected, is_undone

# The results that only other modules know (``present.py``), for the filter on results. The stored
# outcome counts for every other entry.
type KnownResults = Mapping[ActivityResult, Collection[UUID]]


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


def _result(known: KnownResults) -> ColumnElement[str]:
    known_by_now = [
        # One parameter for all IDs, whatever their number.
        (ActivityRecord.id == any_(literal(list(ids), ARRAY(Uuid()))), result.value)
        for result, ids in known.items()
    ]

    return case(
        (is_undone(ActivityRecord), ActivityResult.UNDONE.value),
        (is_corrected(ActivityRecord), ActivityResult.CORRECTED.value),
        *known_by_now,
        else_=ActivityRecord.outcome,
    )


def conditions_of(wanted: ActivityFilter, known: KnownResults) -> list[ColumnElement[bool]]:
    """One condition per field that has a choice; the choices inside a field are joined by or."""
    conditions: list[ColumnElement[bool]] = []

    if wanted.actor_types:
        conditions.append(ActivityRecord.actor_type.in_(wanted.actor_types))

    if wanted.actions:
        conditions.append(ActivityRecord.action.in_(wanted.actions))

    if wanted.topics:
        by_topic: ColumnElement[bool] = topic_column().in_([topic.value for topic in wanted.topics])

        if ActivityTopic.FILAMENT in wanted.topics:
            # One settlement belongs to both the print and the stock it changes.
            by_topic = or_(
                by_topic,
                ActivityRecord.action.in_(
                    (
                        "ledger.consumed",
                        "ledger.consumed_together",
                        "ledger.corrected",
                        "ledger.undone",
                        "ledger.put_back",
                    )
                ),
                ActivityRecord.action.in_(("attempt.logged", "attempt.removed"))
                & ActivityRecord.items.contains([{"kind": "spool"}]),
            )

        conditions.append(by_topic)

    if wanted.target_types:
        conditions.append(ActivityRecord.target_type.in_(wanted.target_types))

    if wanted.item_ids:
        conditions.append(or_(*(_belongs_to(item_id) for item_id in wanted.item_ids)))

    if wanted.results:
        conditions.append(_result(known).in_([result.value for result in wanted.results]))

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


def rows_that_may_read_differently(
    session: Session, wanted: ActivityFilter, actions: Collection[str]
) -> Sequence[ActivityRecord]:
    """The entries of which the stored outcome doesn't tell how they read now.

    Those are the ``actions`` that a module knows the answer to, and everything that was stored as
    waiting: what it is about can be gone. The other filters already narrow them.
    """
    return session.scalars(
        select(ActivityRecord).where(
            or_(
                ActivityRecord.action.in_(actions),
                ActivityRecord.outcome == ActivityOutcome.PROPOSED,
            ),
            *conditions_of(replace(wanted, results=()), {}),
        )
    ).all()
