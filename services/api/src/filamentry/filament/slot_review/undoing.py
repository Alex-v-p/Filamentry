"""Undo a decision to leave usage on its original spool."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEvent, ActivityResult, Actor
from filamentry.core.errors import ConflictError
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry
from filamentry.filament.slot_review.models import SlotReview
from filamentry.filament.slot_review.reviews import KEPT, event


def register(registry: UndoRegistry) -> None:
    registry.add((KEPT,), UndoHandler(preview=_preview, undo=_undo))


def _preview(session: Session, event_id: UUID) -> UndoEffect:
    outcome = _undo(session, OWNER, event_id)
    return UndoEffect(None, outcome.changes, outcome.facts)


def _undo(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    entry = activity.get_event(session, event_id)
    root = entry
    while root.undoes_event_id is not None:
        root = activity.get_event(session, root.undoes_event_id)

    review = session.get(SlotReview, UUID(root.facts["review_id"]), with_for_update=True)
    if review is None or review.keep_event_id != root.id:
        raise ConflictError("This review was answered again.", code="slot_review_changed")

    placed = event(session, review.slot_event_id)
    moved = event(session, review.move_event_id)
    if placed is None or placed.result is ActivityResult.UNDONE:
        raise ConflictError("This slot change was taken back.", code="slot_review_closed")

    if moved is not None and moved.result is not ActivityResult.UNDONE:
        raise ConflictError("These grams have moved.", code="slot_review_changed")

    words = activity.undo_text(session, event_id)
    undone = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="slot.review_changed",
            target_type=entry.target_type,
            target_id=entry.target_id,
            sentence=words.sentence,
            undoes_event_id=event_id,
        ),
    )
    return UndoEffect(undone, {})
