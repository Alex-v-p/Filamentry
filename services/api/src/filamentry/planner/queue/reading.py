"""Read the whole queue, including older builds that predate the first queue edit."""

from collections import defaultdict
from collections.abc import Collection
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from filamentry.core.quick_contracts import QueueItem, UndoRef
from filamentry.planner.builds import stored
from filamentry.planner.items import MOST_COPIES
from filamentry.planner.models import ProjectPlateRow, ProjectRow, QueueRow, RunRow


def existing(project: ProjectRow) -> QueueRow:
    """A legacy project needs no migration or extra row until its first queue edit."""
    return QueueRow(
        id=project.id,
        model_id=project.model_id,
        sets=project.sets,
        skipped=False,
        removed=False,
        missing=[],
        revisions={},
        version=0,
        created_at=project.created_at,
    )


def version(wish: QueueRow, project: ProjectRow | None) -> int:
    return wish.version + (project.version if project else 0)


def current_runs(session: Session, ids: Collection[UUID]) -> dict[UUID, list[UUID]]:
    """One row per copy, using the latest try. A retry never adds another requested copy."""
    rows = session.scalars(
        select(RunRow)
        .join(
            ProjectPlateRow,
            and_(
                ProjectPlateRow.project_id == RunRow.project_id,
                ProjectPlateRow.plate_id == RunRow.plate_id,
            ),
        )
        .where(RunRow.project_id.in_(ids), ProjectPlateRow.is_removed.is_(False))
        .order_by(ProjectPlateRow.position, RunRow.plate_id, RunRow.copy_number, RunRow.try_number)
    )
    copies: dict[UUID, dict[tuple[UUID, int], UUID]] = defaultdict(dict)
    stored_rows = list(rows)
    # The book also accounts for fit verdicts and independently started retries.
    # An unstarted replacement is no longer wanted after Undo or a correction.
    if any(row.retry_of_id for row in stored_rows):
        from filamentry.planner.problem.build import ask, planner_now

        book = ask(session, planner_now(session), for_queue=True).book
        stored_rows = [
            row
            for row in stored_rows
            if not row.retry_of_id or row.id in book.runs or row.retry_of_id not in book.runs
        ]
    for row in stored_rows:
        if row.project_id:
            copies[row.project_id][row.plate_id, row.copy_number] = row.id

    return {project_id: list(by_copy.values()) for project_id, by_copy in copies.items()}


def item(
    wish: QueueRow, project: ProjectRow | None, runs: list[UUID], event: UUID | None = None
) -> QueueItem:
    reasons = [wish.reason] if wish.reason else []
    if wish.missing and not wish.reason:
        count = len(wish.missing)
        reasons.append("1 part needs a plate." if count == 1 else f"{count} parts need plates.")

    if not project and 1 < wish.sets <= MOST_COPIES and reasons:
        reasons[0] = f"{wish.sets} sets · {reasons[0]}"

    if project and project.state == stored.FINISHED:
        state = "complete"
    elif wish.removed or (project and project.state == stored.STOPPED):
        state = "removed"
    elif wish.skipped:
        state = "skipped"
    elif not runs or (wish.reason and project and wish.sets != project.sets):
        state = "waiting"
    else:
        state = "queued"

    return QueueItem(
        item_id=wish.id,
        project_id=project.id if project else None,
        run_ids=runs,
        missing_part_ids=[UUID(value) for value in wish.missing],
        state=state,
        reasons=reasons,
        version=version(wish, project),
        event_id=event,
        undo=UndoRef(kind="planner", id=event) if event else None,
    )


def list_items(session: Session) -> list[QueueItem]:
    projects = {
        project.id: project
        for project in session.scalars(select(ProjectRow).where(ProjectRow.state == stored.OPEN))
    }
    wishes = {key: existing(project) for key, project in projects.items()}
    wishes.update(
        (row.id, row)
        for row in session.scalars(
            select(QueueRow)
            .outerjoin(ProjectRow, ProjectRow.id == QueueRow.id)
            .where(
                QueueRow.removed.is_(False),
                (ProjectRow.id.is_(None)) | (ProjectRow.state == stored.OPEN),
            )
        )
    )
    runs = current_runs(session, projects.keys())
    ordered = sorted(wishes.values(), key=lambda row: (row.created_at, row.id))
    ordered.sort(
        key=lambda row: (
            row.skipped,
            -row.promoted_at.timestamp() if row.promoted_at else 0,
        )
    )
    names = stored.model_names(session, {row.model_id for row in ordered if row.id not in projects})
    result = []
    for row in ordered:
        view = item(row, projects.get(row.id), runs.get(row.id, []))
        if row.id not in projects and row.model_id in names:
            view.reasons = [f"{names[row.model_id]} · {reason}" for reason in view.reasons]
        result.append(view)

    return result
