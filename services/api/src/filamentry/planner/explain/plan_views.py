"""The rows, days and visits of a stored plan, for a proposal and an earlier version."""

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.plan_contracts import StoredPlan
from filamentry.planner.schemas_plan import (
    DayView,
    MoveView,
    PlanRowView,
    PlanSummaryView,
    VisitView,
)


def summary_of(session: Session, plan: StoredPlan) -> PlanSummaryView:
    """With the title that follows from its first cause."""
    not_built()


def rows_of(session: Session, plan: StoredPlan) -> list[PlanRowView]:
    """In the order of the plan, and what is left out after it."""
    not_built()


def days_of(session: Session, plan: StoredPlan) -> list[DayView]:
    not_built()


def visits_of(session: Session, plan: StoredPlan) -> list[VisitView]:
    not_built()


def moves_between(session: Session, before: StoredPlan, now: StoredPlan) -> list[MoveView]:
    """Only plates whose start, place or spool differs."""
    not_built()
