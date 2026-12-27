"""What everything that changes a project shares: its lock, its name and its plates' values."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import LinkedItem, NamePart
from filamentry.core.errors import NotFoundError
from filamentry.library import service as library
from filamentry.planner.models import ProjectRow, RunRow

# What the history calls a project of the planner.
PROJECT = "print_project"


def find_project(session: Session, project_id: UUID) -> ProjectRow:
    """Unlocked, for a preview."""
    project = session.get(ProjectRow, project_id, populate_existing=True)

    if project is None:
        raise NotFoundError("This project does not exist.")

    return project


def lock_project(session: Session, project_id: UUID) -> ProjectRow:
    """The model first, as when adding: so adding, stopping and deleting the model take turns."""
    model_id = find_project(session, project_id).model_id
    library.lock_models_of_prints(session, model_ids=[model_id])

    return session.get_one(ProjectRow, project_id, with_for_update=True, populate_existing=True)


def run_ids_of(session: Session, project_id: UUID, plate_id: UUID | None = None) -> list[UUID]:
    """The planned prints of the project, or only those of one plate."""
    query = select(RunRow.id).where(RunRow.project_id == project_id)

    if plate_id is not None:
        query = query.where(RunRow.plate_id == plate_id)

    return list(session.scalars(query))


def model_name(session: Session, model_id: UUID) -> str | None:
    """None: the model doesn't exist any more."""
    found = library.model_summaries(session, [model_id])

    return found[0].name if found else None


def model_item(model_id: UUID, name: str | None) -> LinkedItem | NamePart:
    """A model that is gone has no name to link to."""
    return NamePart("a deleted model") if name is None else LinkedItem("model", model_id, name)


def plate_value(project_id: UUID, plate_id: UUID) -> str:
    """Names whether a plate belongs to a project, for the undo rules of the history."""
    return f"project.plate:{project_id}:{plate_id}"
