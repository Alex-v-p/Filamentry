"""What the owner said about one revision in one project (``ProjectRevisionRow``)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_models import ProjectRevisionRow


def begin_project(
    session: Session, project_id: UUID, revision_ids: set[UUID], at: datetime
) -> None:
    """Notes when a project of a model with several parts was made, on the clock of its prints.

    That is what "printed before this build" is compared with. ``ProjectRow.created_at`` is on the
    clock of the app, and the recorded demo has another one.
    """
    known = set(
        session.scalars(
            select(ProjectRevisionRow.revision_id).where(
                ProjectRevisionRow.project_id == project_id
            )
        )
    )
    session.add_all(
        ProjectRevisionRow(project_id=project_id, revision_id=one, created_at=at)
        for one in sorted(revision_ids - known)
    )
    session.flush()


def began_at(session: Session, project: ProjectRow) -> datetime:
    first = session.scalar(
        select(ProjectRevisionRow.created_at)
        .where(ProjectRevisionRow.project_id == project.id)
        .order_by(ProjectRevisionRow.created_at)
        .limit(1)
    )

    return project.created_at if first is None else first


def answer_row(session: Session, project: ProjectRow, revision_id: UUID) -> ProjectRevisionRow:
    row = session.scalars(
        select(ProjectRevisionRow)
        .where(
            ProjectRevisionRow.project_id == project.id,
            ProjectRevisionRow.revision_id == revision_id,
        )
        .execution_options(populate_existing=True)
    ).one_or_none()

    if row is None:
        row = ProjectRevisionRow(
            project_id=project.id,
            revision_id=revision_id,
            created_at=began_at(session, project),
        )
        session.add(row)
        session.flush()

    return row
