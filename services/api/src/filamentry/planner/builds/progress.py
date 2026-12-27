"""How far a project is, worked out at every read."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.plan_contracts import BuildProgress


def progress(
    session: Session, model_id: UUID, project_id: UUID | None = None
) -> tuple[BuildProgress, ...]:
    """The projects of the model, open ones first and then newest first, or only this one."""
    not_built()


def progress_of(session: Session, project_id: UUID) -> BuildProgress:
    not_built()
