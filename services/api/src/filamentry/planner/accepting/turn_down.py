"""Keeping the plan there is ("Keep my plan"): the proposal becomes an earlier version."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.planner.not_built import not_built


def turn_down(session: Session, actor: Actor, plan_id: UUID, *, seen_basis: str) -> None:
    """The draft stays as it is. Refused without an accepted plan: then it just stays open."""
    not_built()
