"""What the accepted plan tells ``alerts``: a visit that moved, a short spool, room in the plan."""

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.plan_contracts import Forecast


def report_plan(session: Session, forecast: Forecast) -> None:
    """The needed moment is rounded to 5 minutes, and a visit is named by its plan and first plate,
    so a forecast that wobbles is no news. A demo plan with another source raises nothing."""
    not_built()
