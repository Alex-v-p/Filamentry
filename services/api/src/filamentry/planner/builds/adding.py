"""Adding the chosen models: new projects, or more copies in open ones."""

from collections.abc import Sequence

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_builds import ModelsAdded, NewProject


def add_projects(session: Session, actor: Actor, models: Sequence[NewProject]) -> ModelsAdded:
    """All of them, or none. ``items.add_item`` stays the way for the plates of "Print again"."""
    not_built()
