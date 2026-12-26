"""Undoing an entry from the history itself, whatever module it belongs to.

The module does the work, through its handler in the ``UndoRegistry``. This only finds it, and
refuses with the reason that the history shows. The handler checks everything again under its own
locks, in its own order: locking the entry here first could make two requests wait for each other.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service
from filamentry.activity.contracts import NOT_OFFERED, Actor, UndoAvailability, UndoState
from filamentry.activity.undo import refusal
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry


def preview_undo(session: Session, registry: UndoRegistry, event_id: UUID) -> UndoEffect:
    """What undoing this entry would do, or the refusal. Nothing of it stays."""
    handler = _handler_of(session, registry, event_id)
    # A handler may try it for real, so whatever it wrote is taken back here.
    savepoint = session.begin_nested()

    try:
        return handler.preview(session, event_id)
    finally:
        savepoint.rollback()


def undo_entry(
    session: Session, registry: UndoRegistry, actor: Actor, event_id: UUID
) -> UndoEffect:
    """Undoes it, or puts back what an undo took away. After a refusal nothing may be committed."""
    return _handler_of(session, registry, event_id).undo(session, actor, event_id)


def _handler_of(session: Session, registry: UndoRegistry, event_id: UUID) -> UndoHandler:
    entry = service.get_event(session, event_id, registry=registry)

    if entry.undo.availability is not UndoAvailability.POSSIBLE:
        raise refusal(entry.undo)

    first = entry

    while first.undoes_event_id is not None:
        first = service.get_event(session, first.undoes_event_id)

    handler = registry.handler_for(first.action)

    if handler is None:
        raise refusal(UndoState(UndoAvailability.IMPOSSIBLE, reason=NOT_OFFERED))

    return handler
