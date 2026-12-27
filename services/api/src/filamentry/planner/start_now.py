"""What can start now, and what that does to the accepted plan."""

from datetime import time

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_calculate import StartNowView


def what_can_start(session: Session, back_at: time | None, *, limit: int) -> StartNowView:
    """``back_at`` is a local time; before now means tomorrow. None: today's end of the swap hours.
    The delay of the plan comes from ``follow.forecast``, with the order kept."""
    not_built()
