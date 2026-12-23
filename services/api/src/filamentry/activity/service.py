"""Public functions of the activity module."""

from uuid import UUID

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import (
    ActivityEntry,
    ActivityEvent,
    ActivityFilter,
    ActivityOutcome,
    ActorType,
)
from filamentry.activity.models import ActivityRecord
from filamentry.core.clock import utc_now
from filamentry.core.correlation import current_correlation_id
from filamentry.core.errors import NotFoundError
from filamentry.core.ids import new_id


def record(session: Session, event: ActivityEvent) -> UUID:
    """Writes the event in the caller's transaction, so history and change commit together."""
    created = session.execute(
        insert(ActivityRecord)
        .values(
            id=new_id(),
            occurred_at=utc_now(),
            actor_type=event.actor.type,
            actor_name=event.actor.name,
            action=event.action,
            target_type=event.target_type,
            target_id=event.target_id,
            target_label=event.target_label,
            outcome=event.outcome,
            summary=event.summary,
            changes=event.changes,
            source=event.source,
            ai=event.ai,
            correlation_id=current_correlation_id(),
            corrects_event_id=event.corrects_event_id,
            dedupe_key=event.dedupe_key,
        )
        .on_conflict_do_nothing(index_elements=[ActivityRecord.dedupe_key])
        .returning(ActivityRecord.id)
    ).scalar_one_or_none()

    if created is not None:
        return created

    return session.execute(
        select(ActivityRecord.id).where(ActivityRecord.dedupe_key == event.dedupe_key)
    ).scalar_one()


def _entry(row: ActivityRecord) -> ActivityEntry:
    return ActivityEntry(
        id=row.id,
        occurred_at=row.occurred_at,
        actor_type=ActorType(row.actor_type),
        actor_name=row.actor_name,
        action=row.action,
        target_type=row.target_type,
        target_id=row.target_id,
        target_label=row.target_label,
        outcome=ActivityOutcome(row.outcome),
        summary=row.summary,
        changes=row.changes,
        source=row.source,
        ai=row.ai,
        correlation_id=row.correlation_id,
        corrects_event_id=row.corrects_event_id,
    )


def _conditions(wanted: ActivityFilter) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    exact = (
        (ActivityRecord.actor_type, wanted.actor_type),
        (ActivityRecord.action, wanted.action),
        (ActivityRecord.target_type, wanted.target_type),
        (ActivityRecord.target_id, wanted.target_id),
        (ActivityRecord.outcome, wanted.outcome),
        (
            ActivityRecord.correlation_id,
            str(wanted.correlation_id) if wanted.correlation_id else None,
        ),
    )

    for column, value in exact:
        if value is not None:
            conditions.append(column == value)

    if wanted.since is not None:
        conditions.append(ActivityRecord.occurred_at >= wanted.since)

    if wanted.until is not None:
        conditions.append(ActivityRecord.occurred_at < wanted.until)

    if wanted.text:
        # autoescape: % and _ typed by the owner are ordinary characters.
        conditions.append(
            or_(
                ActivityRecord.summary.icontains(wanted.text, autoescape=True),
                ActivityRecord.target_label.icontains(wanted.text, autoescape=True),
            )
        )

    return conditions


def list_events(
    session: Session, wanted: ActivityFilter, *, limit: int, offset: int = 0
) -> tuple[list[ActivityEntry], int]:
    """The matching events, newest first, and how many match in total."""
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
    )

    return [_entry(row) for row in rows], total


def get_event(session: Session, event_id: UUID) -> ActivityEntry:
    row = session.get(ActivityRecord, event_id)

    if row is None:
        raise NotFoundError("This history entry does not exist.")

    return _entry(row)


def _related_conditions(entry: ActivityEntry) -> list[ColumnElement[bool]]:
    return [
        ActivityRecord.correlation_id == entry.correlation_id,
        ActivityRecord.id != entry.id,
    ]


def count_related_events(session: Session, entry: ActivityEntry) -> int:
    if entry.correlation_id is None:
        return 0

    return session.execute(
        select(func.count()).select_from(ActivityRecord).where(*_related_conditions(entry))
    ).scalar_one()


def related_events(session: Session, entry: ActivityEntry, *, limit: int) -> list[ActivityEntry]:
    """The other events of the same logical task, oldest first."""
    if entry.correlation_id is None:
        return []

    rows = session.scalars(
        select(ActivityRecord)
        .where(*_related_conditions(entry))
        .order_by(ActivityRecord.occurred_at, ActivityRecord.id)
        .limit(limit)
    )

    return [_entry(row) for row in rows]
