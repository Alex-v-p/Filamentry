"""What open projects do when the parts of their model change, or when prints get a result.

A finished or stopped project keeps its own copy of parts, numbers and purposes. An edit made while
it was closed never reaches it; an edit made after it was opened again does (D10, "Behaviour").
The functions about parts are for jobs of the planner (``listening.py``), right after the change:
they lock rows of projects, and whoever changes a part can hold locks that go after those.
"""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.library.contracts import PartInfo, PartKind
from filamentry.library.part_edits import PartsEdited
from filamentry.planner import plan_store
from filamentry.planner.builds import snapshots
from filamentry.planner.builds.finishing import (
    FinishingEdit,
    finished_by,
    settle_all,
    settle_projects,
)
from filamentry.planner.builds.pieces import take_late_pieces
from filamentry.planner.builds.stored import FINISHED, OPEN, lock_projects
from filamentry.planner.models import ProjectPartRow, ProjectRow, QueueRow
from filamentry.planner.projects import plate_ids_of
from filamentry.planner.queue.service import refresh_waiting


def follow_prints(session: Session) -> None:
    """For the planner's own round, after prints got a result: older pieces go where the owner said,
    and projects are finished or opened again. Safe to run at any time and twice."""
    refresh_waiting(session)
    take_late_pieces(session)
    settle_all(session)


def follow_revision(session: Session, part_id: UUID) -> None:
    """The revision that is in use now, which can be a later one than when the job was made."""
    plan_store.lock_planner(session)
    model_ids = session.scalars(
        select(ProjectRow.model_id)
        .join(ProjectPartRow, ProjectPartRow.project_id == ProjectRow.id)
        .where(ProjectPartRow.part_id == part_id, ProjectRow.state == OPEN)
        .distinct()
    ).all()

    for parts in library.parts_of_models(session, model_ids).values():
        for part in parts:
            if part.part_id == part_id and part.best_revision is not None:
                revision_in_use(session, part_id, part.best_revision.revision_id)


def follow_edit(session: Session, edited: PartsEdited) -> None:
    """Every part of one edit, or of its undo."""
    plan_store.lock_planner(session)

    # A model that was deleted since has no parts to go by.
    if edited.model_id not in library.parts_of_models(session, [edited.model_id]):
        return

    for part_id in edited.part_ids:
        part_edited(
            session,
            edited.model_id,
            part_id,
            edit_id=edited.edit_id,
            undoes_id=edited.undoes_id,
        )


def revision_in_use(session: Session, part_id: UUID, revision_id: UUID) -> None:
    """Open projects go on with this revision; whether pieces of the one before still
    count is a question for the owner (``revisions.set_counts``)."""
    project_ids = session.scalars(
        select(ProjectPartRow.project_id)
        .join(ProjectRow, ProjectRow.id == ProjectPartRow.project_id)
        .where(
            ProjectPartRow.part_id == part_id,
            ProjectPartRow.revision_id != revision_id,
            ~ProjectRow.id.in_(select(QueueRow.id)),
            ProjectRow.state == OPEN,
        )
    ).all()

    if not project_ids:
        return

    lock_projects(session, project_ids)

    for row in _rows_of(session, project_ids, part_id):
        row.revision_id = revision_id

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

    part = next(
        (one for one in library.parts_of(session, model_id) if one.part_id == part_id), None
    )
    _follow_missing(session, model_id, project_ids, part_id, part)
    if not project_ids:
        session.flush()
        return []

    projects = lock_projects(session, project_ids)

    for project_id, project in projects.items():
        if project.state == FINISHED:
            # The project's own copy of a part that was removed, with its colours.
            snapshots.put_back(session, finished[project_id].before)

    before = {project_id: snapshots.take(session, [project_id]) for project_id in projects}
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


def _follow_missing(
    session: Session,
    model_id: UUID,
    project_ids: Collection[UUID],
    part_id: UUID,
    part: PartInfo | None,
) -> None:
    """Keep the pin for Undo, even while the model waits for its first plate."""
    key = str(part_id)
    wishes = session.scalars(
        select(QueueRow)
        .outerjoin(ProjectRow, ProjectRow.id == QueueRow.id)
        .where(
            QueueRow.model_id == model_id,
            QueueRow.removed.is_(False),
            QueueRow.part_id.is_(None),
            QueueRow.revision_id.is_(None),
            QueueRow.plate_id.is_(None),
            or_(ProjectRow.id.is_(None), ProjectRow.id.in_(project_ids)),
        )
    )
    for wish in wishes:
        if key not in wish.revisions:
            continue
        missing = set(wish.missing)
        missing.discard(key)
        if part and part.kind != PartKind.OPTIONAL:
            plates = imports.plate_requirements(session, list(plate_ids_of(session, wish.id)))
            if not any(
                str(one.revision_id) == wish.revisions[key]
                for plate in plates.values()
                for one in plate.contents
            ):
                missing.add(key)
        wish.missing = sorted(missing)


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
