"""Undoing entries of the imports module from the history (``core/undo.py``)."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER, Actor
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry
from filamentry.imports import figure_answers, plate_contents


def register(registry: UndoRegistry) -> None:
    registry.add(plate_contents.UNDOABLE_ACTIONS, plate_contents.UNDO_HANDLER)
    registry.add(
        ("estimate.confirmed", "plate.project_chosen", "plate.project_replaced"),
        UndoHandler(preview=_preview_figures, undo=_undo_figures),
    )


def _undo_figures(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    undone_id = figure_answers.undo_event(session, actor, event_id)

    return UndoEffect(undone_id, {})


def _preview_figures(session: Session, event_id: UUID) -> UndoEffect:
    savepoint = session.begin_nested()

    try:
        _undo_figures(session, OWNER, event_id)
    finally:
        savepoint.rollback()

    return UndoEffect(None, {})
