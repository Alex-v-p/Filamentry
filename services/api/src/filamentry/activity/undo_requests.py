"""Undoing an entry from the history itself, whatever module it belongs to.

The module does the work, through its handler in the ``UndoRegistry``. This only finds it, and
refuses with the reason that the history shows. The handler checks everything again under its own
locks, in its own order: locking the entry here first could make two requests wait for each other.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service
from filamentry.activity.contracts import NOT_OFFERED, Actor, UndoAvailability, UndoState
from filamentry.activity.undo import first_action_of, refusal
from filamentry.core.errors import ConflictError
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry


def preview_undo(session: Session, registry: UndoRegistry, event_id: UUID) -> UndoEffect:
    """What undoing this entry would do, or the refusal. Nothing of it stays."""
    with _newer_values_in_words(session, registry, event_id):
        # A handler may try it for real, so whatever it wrote is taken back here.
        savepoint = session.begin_nested()

        try:
            if registry.print_undos and registry.preview_print_undo:
                step = registry.print_undos(session, [event_id]).get(event_id)
                if step:
                    return registry.preview_print_undo(session, step)
            return _handler_of(session, registry, event_id).preview(session, event_id)
        finally:
            savepoint.rollback()


def undo_entry(
    session: Session, registry: UndoRegistry, actor: Actor, event_id: UUID
) -> UndoEffect:
    """Undoes it, or puts back what an undo took away. After a refusal nothing may be committed."""
    with _newer_values_in_words(session, registry, event_id):
        return _handler_of(session, registry, event_id).undo(session, actor, event_id)


@contextmanager
def _newer_values_in_words(
    session: Session, registry: UndoRegistry, event_id: UUID
) -> Iterator[None]:
    """Adds ``newer_detail`` to a refusal, whether the history or the module gave it."""
    try:
        yield
    except ConflictError as refused:
        newer_changes = refused.context.get("newer_changes")

        if newer_changes:
            handler = registry.handler_for(first_action_of(session, event_id))

            if handler is not None and handler.newer_detail is not None:
                refused.context["newer_detail"] = handler.newer_detail(newer_changes)

        raise


def _handler_of(session: Session, registry: UndoRegistry, event_id: UUID) -> UndoHandler:
    entry = service.get_event(session, event_id, registry=registry)

    if entry.undo.availability is not UndoAvailability.POSSIBLE:
        raise refusal(entry.undo)

    handler = registry.handler_for(first_action_of(session, event_id))

    if handler is None:
        raise refusal(UndoState(UndoAvailability.IMPOSSIBLE, reason=NOT_OFFERED))

    return handler
