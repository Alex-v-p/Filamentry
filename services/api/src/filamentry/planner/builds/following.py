"""What open projects do when the parts of their model change, or when prints get a result.

A finished or stopped project keeps its own copy of parts, numbers and purposes. An edit made while
it was closed never reaches it; an edit made after it was opened again does (D10, "Behaviour").
The functions about parts are for whoever changes a part, in the same transaction. They lock only
rows of projects, because the caller can hold the locks of prints and spools.
"""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from filamentry.library import service as library
from filamentry.library.contracts import PartInfo, PartKind
from filamentry.library.in_use import RevisionInUse
from filamentry.planner.builds import snapshots
from filamentry.planner.builds.finishing import (
    FinishingEdit,
    finished_by,
    settle_all,
    settle_projects,
)
from filamentry.planner.builds.pieces import take_late_pieces
from filamentry.planner.builds.stored import FINISHED, OPEN, lock_projects
from filamentry.planner.models import ProjectPartRow, ProjectRow


def follow_prints(session: Session) -> None:
    """For the planner's own round, after prints got a result: older pieces go where the owner said,
    and projects are finished or opened again. Safe to run at any time and twice."""
    take_late_pieces(session)
    settle_all(session)


def revision_in_use(session: Session, event: RevisionInUse) -> None:
    """A listener. Open projects go on with this revision; whether pieces of the one before still
    count is a question for the owner (``revisions.set_counts``)."""
    project_ids = session.scalars(
        select(ProjectPartRow.project_id)
        .join(ProjectRow, ProjectRow.id == ProjectPartRow.project_id)
        .where(
            ProjectPartRow.part_id == event.part_id,
            ProjectPartRow.revision_id != event.revision_id,
            ProjectRow.state == OPEN,
        )
    ).all()

    if not project_ids:
        return

    lock_projects(session, project_ids)

    for row in _rows_of(session, project_ids, event.part_id):
        row.revision_id = event.revision_id

    session.flush()
    settle_projects(session, project_ids)


def part_edited(
    session: Session,
    model_id: UUID,
    part_id: UUID,
    *,
    edit_id: UUID | None = None,
    undoes_id: UUID | None = None,
) -> list[UUID]:
    """The number, the purpose, or whether the part is there changed. Only this part is copied: an
    edit that a project missed while it was closed stays away. Returns the projects it reached.

    ``edit_id`` is the entry of the edit in the history. An undo is an edit too, and ``undoes_id``
    is then the entry that it undoes: a project that was finished by that one follows as well, and
    is open again (D10, criterion 45).
    """
    finished = {} if undoes_id is None else finished_by(session, model_id, undoes_id)
    project_ids = list(
        session.scalars(
            select(ProjectRow.id).where(
                ProjectRow.model_id == model_id,
                or_(
                    ProjectRow.state == OPEN,
                    and_(ProjectRow.state == FINISHED, ProjectRow.id.in_(finished)),
                ),
            )
        )
    )

    if not project_ids:
        return []

    projects = lock_projects(session, project_ids)

    for project_id, project in projects.items():
        if project.state == FINISHED:
            # The project's own copy of a part that was removed, with its colours.
            snapshots.put_back(session, finished[project_id].before)

    before = {project_id: snapshots.take(session, [project_id]) for project_id in projects}
    part = next(
        (one for one in library.parts_of(session, model_id) if one.part_id == part_id), None
    )
    rows = {row.project_id: row for row in _rows_of(session, project_ids, part_id)}

    for project_id in projects:
        _copy_part(session, project_id, rows.get(project_id), part)

    edits = {}

    if edit_id is not None:
        edits = {
            project_id: FinishingEdit(
                edit_id, snapshots.difference(old, snapshots.take(session, [project_id]))
            )
            for project_id, old in before.items()
        }

    settle_projects(session, project_ids, edits=edits)

    return project_ids


def _copy_part(
    session: Session, project_id: UUID, row: ProjectPartRow | None, part: PartInfo | None
) -> None:
    if part is None:
        # Removed, or merged into another part: what was printed of it counts nowhere.
        if row is not None:
            session.delete(row)

        return

    if row is not None:
        row.needed = part.quantity
        row.kind = part.kind
        return

    if part.best_revision is not None:
        session.add(
            ProjectPartRow(
                project_id=project_id,
                part_id=part.part_id,
                revision_id=part.best_revision.revision_id,
                needed=part.quantity,
                kind=part.kind,
                is_included=part.kind is not PartKind.OPTIONAL,
            )
        )


def _rows_of(
    session: Session, project_ids: Collection[UUID], part_id: UUID
) -> list[ProjectPartRow]:
    return list(
        session.scalars(
            select(ProjectPartRow)
            .where(ProjectPartRow.project_id.in_(project_ids), ProjectPartRow.part_id == part_id)
            .execution_options(populate_existing=True)
        )
    )
