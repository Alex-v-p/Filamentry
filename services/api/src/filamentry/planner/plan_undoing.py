"""Undoing the entries about an accepted plan, from the history and from the planner's own route.

The work is in ``accepting/undo.py``. The settings, dates and plates of a project have theirs in
``undoing.py``, which passes an entry that ``is_about_a_plan`` on to here before it locks anything.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry
from filamentry.planner.accepting import history
from filamentry.planner.accepting.undo import (
    is_about_a_plan,
    preview_undo_accepting,
    undo_accepting,
)
from filamentry.planner.contracts import PlannerUndo

__all__ = ["is_about_a_plan", "preview_undo_accepting", "register", "undo_accepting"]


def register(registry: UndoRegistry) -> None:
    """Lets the history undo accepting a plan (``core/undo.py``)."""
    registry.add(history.UNDOABLE, UndoHandler(preview=_preview, undo=_undo))


def _preview(session: Session, event_id: UUID) -> UndoEffect:
    return _effect(preview_undo_accepting(session, event_id))


def _undo(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    return _effect(undo_accepting(session, actor, event_id))


def _effect(done: PlannerUndo) -> UndoEffect:
    return UndoEffect(event_id=done.event_id, changes=done.changes, facts={"detail": done.detail})
