"""Earlier versions: accepted plans, and those that were turned down."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_accept import VersionView
from filamentry.planner.schemas_calculate import CalculationView
from filamentry.planner.schemas_plan import PlanSummaryView


def list_versions(
    session: Session, *, limit: int, offset: int
) -> tuple[list[PlanSummaryView], int]:
    """The newest first, and how many there are."""
    not_built()


def read_version(session: Session, plan_id: UUID) -> VersionView:
    not_built()


def propose_again(session: Session, actor: Actor, plan_id: UUID) -> CalculationView:
    """One proposal in that order, without its finished plates. The draft only gets the choices
    that differ, and no pins."""
    not_built()
