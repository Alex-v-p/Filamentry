"""The projects page."""

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_builds import ProjectFilter, ProjectSort, ProjectsView


def list_projects(
    session: Session, *, shown: ProjectFilter, sort: ProjectSort, limit: int, offset: int
) -> ProjectsView:
    not_built()
