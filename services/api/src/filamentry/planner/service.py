"""Public functions of the planner module. Other modules call these, never the tables."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.planner.contracts import MaterialVerdict, ModelNeeds, PlanFacts


def model_needs(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, ModelNeeds]:
    raise NotImplementedError


def check_models(
    session: Session, model_ids: Sequence[UUID], *, loaded_only: bool
) -> dict[UUID, MaterialVerdict]:
    raise NotImplementedError


def check_needs(
    session: Session, needs: Sequence[ModelNeeds], *, loaded_only: bool
) -> list[MaterialVerdict]:
    raise NotImplementedError


def plan_facts(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, PlanFacts]:
    """Empty until the planner has plans."""
    return {}
