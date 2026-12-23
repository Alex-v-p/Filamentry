"""Public functions of the activity module."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity import queries, undo
from filamentry.activity.contracts import (
    TOPIC_KINDS,
    ActivityEntry,
    ActivityEvent,
    ActivityFilter,
    ActivityGroup,
    ActivityOutcome,
    ActivityResult,
    ActivityTopic,
    ActorType,
    LinkedItem,
    UndoAvailability,
)
from filamentry.activity.models import ActivityRecord
from filamentry.core.clock import utc_now
from filamentry.core.correlation import current_correlation_id
from filamentry.core.errors import NotFoundError
from filamentry.core.ids import new_id

# A group shows its first steps; the rest is found by filtering on the correlation ID.
GROUP_STEPS_LIMIT = 50


# --- Recording ----------------------------------------------------------------------------------


def record(session: Session, event: ActivityEvent) -> UUID:
    """Writes the event in the caller's transaction, so history and change commit together.

    An undo (``undoes_event_id``) is refused when the entry was undone already or can no longer be
    undone.
    """
    earlier = _find_delivered(session, event.dedupe_key)

    if earlier is not None:
        return earlier

    undo_values = _undo_values(session, event)
    now = utc_now()

    created = session.execute(
        insert(ActivityRecord)
        .values(
            id=new_id(),
            occurred_at=event.occurred_at or now,
            recorded_at=now,
            actor_type=event.actor.type,
            actor_name=event.actor.name,
            action=event.action,
            target_type=event.target_type,
            target_id=event.target_id,
            target_label=event.target_label,
            outcome=event.outcome,
            summary=event.summary,
            facts=event.facts,
            items=_stored_items(event),
            changes=event.changes,
            source=event.source,
            sample=event.sample,
            ai=event.ai,
            correlation_id=current_correlation_id(),
            corrects_event_id=event.corrects_event_id,
            dedupe_key=event.dedupe_key,
            **undo_values,
        )
        .on_conflict_do_nothing(index_elements=[ActivityRecord.dedupe_key])
        .returning(ActivityRecord.id)
    ).scalar_one_or_none()

    if created is not None:
        return created

    # The same event was delivered twice at the same moment.
    return session.execute(
        select(ActivityRecord.id).where(ActivityRecord.dedupe_key == event.dedupe_key)
    ).scalar_one()


def _find_delivered(session: Session, dedupe_key: str | None) -> UUID | None:
    if dedupe_key is None:
        return None

    return session.scalar(select(ActivityRecord.id).where(ActivityRecord.dedupe_key == dedupe_key))


def _undo_values(session: Session, event: ActivityEvent) -> dict[str, Any]:
    if event.undoes_event_id is None:
        return {
            "undo_possible": event.undo.possible,
            "undo_reason": event.undo.reason,
            "undo_depends_on": list(event.undo.depends_on),
            "ends_undo": event.ends_undo,
        }

    if event.ends_undo:
        # The value goes back to what an older entry set, so that entry can be undone again.
        raise ValueError("An undo cannot end the undo of other entries.")

    root, number = undo.lock_for_undo(session, event.undoes_event_id)

    return {
        "undo_possible": root.undo_possible,
        "undo_reason": root.undo_reason,
        "undo_depends_on": root.undo_depends_on,
        "ends_undo": {},
        "undoes_event_id": event.undoes_event_id,
        "undo_root_id": root.id,
        "undo_number": number,
    }


def _stored_items(event: ActivityEvent) -> list[dict[str, Any]]:
    items = list(event.items)

    if event.target_id is not None and all(item.id != event.target_id for item in items):
        items.insert(0, LinkedItem(event.target_type, event.target_id, event.target_label))

    return [
        {
            "kind": item.kind,
            "id": str(item.id),
            "name": item.name,
            "code": item.code,
            "facts": item.facts,
        }
        for item in items
    ]


def require_undoable(session: Session, event_id: UUID) -> ActivityEntry:
    """The entry, locked against a second undo until the transaction ends, or a refusal.

    For the module that is about to undo it. That module still compares the present value itself:
    history only knows about changes that were recorded.
    """
    undo.lock_for_undo(session, event_id)

    return get_event(session, event_id)


# --- Reading ------------------------------------------------------------------------------------


def _topic_of(target_type: str) -> ActivityTopic:
    for topic, kinds in TOPIC_KINDS.items():
        if target_type in kinds:
            return topic

    return ActivityTopic.SETTINGS


def _entries(session: Session, rows: Sequence[ActivityRecord]) -> list[ActivityEntry]:
    """The rows with what newer entries say about them."""
    if not rows:
        return []

    states = undo.undo_states(session, rows)
    corrections = undo.corrected_by(session, rows)
    entries = []

    for row in rows:
        result = ActivityResult(row.outcome)

        if states[row.id].availability is UndoAvailability.UNDONE:
            result = ActivityResult.UNDONE
        elif row.id in corrections:
            result = ActivityResult.CORRECTED

        entries.append(
            ActivityEntry(
                id=row.id,
                occurred_at=row.occurred_at,
                recorded_at=row.recorded_at,
                actor_type=ActorType(row.actor_type),
                actor_name=row.actor_name,
                action=row.action,
                topic=_topic_of(row.target_type),
                target_type=row.target_type,
                target_id=row.target_id,
                target_label=row.target_label,
                items=tuple(LinkedItem(**{**item, "id": UUID(item["id"])}) for item in row.items),
                outcome=ActivityOutcome(row.outcome),
                result=result,
                summary=row.summary,
                facts=row.facts,
                changes=row.changes,
                source=row.source,
                sample=row.sample,
                ai=row.ai,
                correlation_id=row.correlation_id,
                corrects_event_id=row.corrects_event_id,
                corrected_by_event_id=corrections.get(row.id),
                undoes_event_id=row.undoes_event_id,
                undo=states[row.id],
            )
        )

    return entries


def list_events(
    session: Session, wanted: ActivityFilter, *, limit: int, offset: int = 0
) -> tuple[list[ActivityEntry], int]:
    """The matching events, newest first, and how many match in total."""
    rows, total = queries.page_of_entries(session, wanted, limit=limit, offset=offset)

    return _entries(session, rows), total


def list_groups(
    session: Session, wanted: ActivityFilter, *, limit: int, offset: int = 0
) -> tuple[list[ActivityGroup], int]:
    """Entries grouped by the request they followed from, and how many groups match in total.

    A group matches as a whole when one of its steps does. The newest last step comes first.
    """
    found, total = queries.page_of_groups(
        session, wanted, limit=limit, offset=offset, steps_limit=GROUP_STEPS_LIMIT
    )
    rows = [row for _, steps, _ in found for row in steps]
    entries = {entry.id: entry for entry in _entries(session, rows)}

    groups = [
        ActivityGroup(
            correlation_id=steps[0].correlation_id,
            occurred_at=occurred_at,
            steps=tuple(entries[row.id] for row in steps),
            step_count=count,
        )
        for count, steps, occurred_at in found
    ]

    return groups, total


def get_event(session: Session, event_id: UUID) -> ActivityEntry:
    row = session.get(ActivityRecord, event_id)

    if row is None:
        raise NotFoundError("This history entry does not exist.")

    return _entries(session, [row])[0]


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
    ).all()

    return _entries(session, rows)
