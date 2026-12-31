"""Public functions of the activity module."""

from collections.abc import Collection
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity import days, queries, sentences, undo
from filamentry.activity.contracts import (
    ActivityEntry,
    ActivityEvent,
    ActivityFilter,
    ActivityGroup,
    ActorType,
    Sentence,
    UndoText,
    Wording,
)
from filamentry.activity.contracts_list import ActivityDays, NewActivity
from filamentry.activity.days import groups_of
from filamentry.activity.entries import entries_of, known_results
from filamentry.activity.models import ActivityRecord
from filamentry.activity.naming import items_like
from filamentry.activity.samples import key_of_sample
from filamentry.activity.stored import linked_again, read_parts, text_of
from filamentry.core.clock import utc_now
from filamentry.core.correlation import current_correlation_id
from filamentry.core.errors import NotFoundError
from filamentry.core.ids import new_id
from filamentry.core.undo import UndoRegistry

__all__ = [
    "GROUP_STEPS_LIMIT",
    "count_entries",
    "count_per_actor",
    "count_related_events",
    "get_event",
    "items_like",
    "list_days",
    "list_events",
    "list_groups",
    "new_groups",
    "record",
    "related_events",
    "require_undoable",
    "undo_text",
]

# A group shows its first steps; the rest is found by filtering on the correlation ID.
GROUP_STEPS_LIMIT = 50


# --- Recording ----------------------------------------------------------------------------------


def record(session: Session, event: ActivityEvent) -> UUID:
    """Writes the event in the caller's transaction, so history and change commit together.

    An undo (``undoes_event_id``) is refused when the entry was undone already or can no longer be
    undone. Its words come from ``undo_text``.
    """
    earlier = _find_delivered(session, event.dedupe_key)

    if earlier is not None:
        return earlier

    root, undo_values = _undo_values(session, event)
    text = text_of(event, inherited=linked_again(root.items) if root else [])
    dedupe_key = event.dedupe_key

    if event.sample and dedupe_key is None:
        dedupe_key = key_of_sample(event.action, event.occurred_at, text.summary)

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
            sentence=text.sentence,
            detail=text.detail,
            summary=text.summary,
            facts=event.facts,
            items=text.items,
            changes=event.changes,
            source=event.source,
            sample=event.sample,
            ai=event.ai,
            correlation_id=current_correlation_id(),
            corrects_event_id=event.corrects_event_id,
            dedupe_key=dedupe_key,
            **undo_values,
        )
        .on_conflict_do_nothing(index_elements=[ActivityRecord.dedupe_key])
        .returning(ActivityRecord.id)
    ).scalar_one_or_none()

    if created is not None:
        return created

    # The same event was delivered twice at the same moment.
    return session.execute(
        select(ActivityRecord.id).where(ActivityRecord.dedupe_key == dedupe_key)
    ).scalar_one()


def _find_delivered(session: Session, dedupe_key: str | None) -> UUID | None:
    if dedupe_key is None:
        return None

    return session.scalar(select(ActivityRecord.id).where(ActivityRecord.dedupe_key == dedupe_key))


def _undo_values(
    session: Session, event: ActivityEvent
) -> tuple[ActivityRecord | None, dict[str, Any]]:
    """The entry an undo started from, if this is one, and the columns about undoing."""
    if event.undoes_event_id is None:
        return None, {
            "undo_possible": event.undo.possible,
            "undo_reason": event.undo.reason,
            "undo_depends_on": list(event.undo.depends_on),
            "ends_undo": event.ends_undo,
        }

    if event.ends_undo:
        # Which values it changes follows from the entry it undoes.
        raise ValueError("An undo cannot end the undo of other entries.")

    root, number = undo.lock_for_undo(session, event.undoes_event_id)

    return root, {
        "undo_possible": root.undo_possible,
        "undo_reason": root.undo_reason,
        "undo_depends_on": root.undo_depends_on,
        "ends_undo": {},
        "undoes_event_id": event.undoes_event_id,
        "undo_root_id": root.id,
        "undo_number": number,
    }


def require_undoable(session: Session, event_id: UUID) -> ActivityEntry:
    """The entry, locked against a second undo until the transaction ends, or a refusal.

    For the module that is about to undo it. That module still compares the present value itself:
    history only knows about changes that were recorded.
    """
    undo.lock_for_undo(session, event_id)

    return get_event(session, event_id)


def undo_text(
    session: Session,
    event_id: UUID,
    *,
    thing: Wording | None = None,
    change: Wording | None = None,
) -> UndoText:
    """The words for undoing this entry, or a refusal as in ``require_undoable``.

    "Undid the weighing of White W-02" with a ``thing``, else "Undid: " and the sentence of the
    entry it started from. Undoing an undo reads "Put back". ``change`` is what it does to the
    values: "Filament left 584 g to 566 g."
    """
    root, number = undo.lock_for_undo(session, event_id)
    undone_entry = session.get_one(ActivityRecord, event_id)

    verb = "Undid" if number % 2 == 1 else "Put back"
    original = Sentence(read_parts(root.sentence))
    undoes = f"Undoes the entry of {sentences.moment(undone_entry.occurred_at)}."

    return UndoText(
        sentence=t"{verb}: {original}" if thing is None else t"{verb} {thing}",
        detail=undoes if change is None else t"{change} {undoes}",
    )


# --- Reading ------------------------------------------------------------------------------------


def list_events(
    session: Session,
    wanted: ActivityFilter,
    *,
    limit: int,
    offset: int = 0,
    registry: UndoRegistry | None = None,
) -> tuple[list[ActivityEntry], int]:
    """The matching events, newest first, and how many match in total.

    With the ``registry`` they read as the owner sees them: answered, gone, or without an undo in
    the history. Only a route has it; another module asks what the history itself knows.
    """
    known = known_results(session, wanted, registry)
    rows, total = queries.page_of_entries(session, wanted, known, limit=limit, offset=offset)

    return entries_of(session, rows, registry), total


def list_groups(
    session: Session,
    wanted: ActivityFilter,
    *,
    limit: int,
    offset: int = 0,
    registry: UndoRegistry | None = None,
) -> tuple[list[ActivityGroup], int]:
    """Entries grouped by the request they followed from, and how many groups match in total.

    A group matches as a whole when one of its steps does. The newest last step comes first.
    """
    known = known_results(session, wanted, registry)
    found, total = queries.page_of_groups(session, wanted, known, limit=limit, offset=offset)

    return groups_of(session, found, registry, steps_limit=GROUP_STEPS_LIMIT), total


def list_days(
    session: Session, wanted: ActivityFilter, registry: UndoRegistry, *, before: str | None = None
) -> ActivityDays:
    """One part of the list: 7 days counted back from the newest group that wasn't shown yet.

    ``before`` is ``ActivityDays.older`` of the part above it.
    """
    return days.list_days(session, wanted, registry, before=before, steps_limit=GROUP_STEPS_LIMIT)


def new_groups(
    session: Session, wanted: ActivityFilter, registry: UndoRegistry, *, since: datetime | None
) -> NewActivity:
    """What was written after ``since`` (``ActivityTotals.newest_recorded_at``), by the real clock.

    None: the history was still empty then. A group that got another step is new too.
    """
    return days.new_groups(session, wanted, registry, since=since, steps_limit=GROUP_STEPS_LIMIT)


def count_per_actor(
    session: Session, wanted: ActivityFilter, registry: UndoRegistry
) -> dict[ActorType, int]:
    """How many groups each choice of "Who" would show, with the other filters applied.

    A group counts for everyone who did a step in it, so these can add up to more than the total.
    """
    found = queries.groups_per_actor(session, wanted, known_results(session, wanted, registry))

    return {actor_type: found.get(actor_type, 0) for actor_type in ActorType}


def count_entries(session: Session, *, without_actions: Collection[str] = ()) -> int:
    """How many entries there are, samples included, leaving out these actions.

    Entries are never deleted. So the number now less the number in a backup is how many were
    written since that backup was made, whatever time they show.
    """
    return session.execute(
        select(func.count())
        .select_from(ActivityRecord)
        .where(ActivityRecord.action.not_in(without_actions))
    ).scalar_one()


def get_event(
    session: Session, event_id: UUID, *, registry: UndoRegistry | None = None
) -> ActivityEntry:
    row = session.get(ActivityRecord, event_id)

    if row is None:
        raise NotFoundError("This history entry does not exist.")

    return entries_of(session, [row], registry)[0]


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


def related_events(
    session: Session, entry: ActivityEntry, *, limit: int, registry: UndoRegistry | None = None
) -> list[ActivityEntry]:
    """The other events of the same logical task, oldest first."""
    if entry.correlation_id is None:
        return []

    rows = session.scalars(
        select(ActivityRecord)
        .where(*_related_conditions(entry))
        .order_by(ActivityRecord.occurred_at, ActivityRecord.id)
        .limit(limit)
    ).all()

    return entries_of(session, rows, registry)
