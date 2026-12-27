"""The list of models that can be added to the plan."""

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_builds import AddModelsFilter, ModelsToAdd


def models_to_add(
    session: Session, *, search: str, chosen: AddModelsFilter, limit: int, offset: int
) -> ModelsToAdd:
    """Newest first, without archived ones."""
    not_built()
