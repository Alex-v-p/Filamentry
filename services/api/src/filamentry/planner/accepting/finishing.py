"""Ending a plan of which every plate is good or left out by the owner."""

from datetime import datetime

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built


def finish_if_done(session: Session, at: datetime) -> bool:
    """Requires ``lock_planner``. A colour on "Don't know yet" keeps its grams afterwards."""
    not_built()
