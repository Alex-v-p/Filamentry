"""Public functions of the activity module."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import ActivityEvent
from filamentry.activity.models import ActivityRecord
from filamentry.core.clock import utc_now
from filamentry.core.correlation import current_correlation_id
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
