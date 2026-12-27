"""What new figures ask beyond the reservation of a planned print."""

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.plan_contracts import ExtraWanted


def extra_wanted(session: Session) -> tuple[ExtraWanted, ...]:
    """Whoever says what is free for something new takes these off, until a new plan is accepted.
    ``spools`` doesn't know them."""
    not_built()
