"""Undo after accepting: the plan before it with its reservations, the draft and the rules.

``undoing.py`` calls these for the entries of an accepted plan.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.planner.contracts import PlannerUndo
from filamentry.planner.not_built import not_built


def preview_undo_accepting(session: Session, event_id: UUID) -> PlannerUndo:
    not_built()


def undo_accepting(session: Session, actor: Actor, event_id: UUID) -> PlannerUndo:
    """Refused once a print of it started, a weight was saved, another plan was accepted, or a
    spool that it would reserve on came in use."""
    not_built()
