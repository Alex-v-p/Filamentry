"""Taking a plate out of a project, and undoing that (D5, "Remove from this plan").

ASSUMPTION(plan-draft): there is no draft yet, so it changes the project itself, at once. Its
planned prints are kept aside for Undo. Nothing here frees filament: an accepted plan keeps the
plate and its grams until the owner accepts a new one.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import CHANGED_SINCE, ActivityEvent, Actor, NamePart, UndoRule
from filamentry.activity.sentences import change, counted
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.imports import service as imports
from filamentry.planner.contracts import ItemRefusal, ProjectState, RemovedPlate
from filamentry.planner.models import ProjectPlateRow, ProjectRow
from filamentry.planner.projects import (
    PROJECT,
    has_print_of_plate,
    lock_project,
    model_item,
    model_name,
    plate_value,
    prints_of_project,
    run_ids_of,
)
from filamentry.printer import service as printer


def remove_plate(
    session: Session, actor: Actor, project_id: UUID, plate_id: UUID, *, version: int
) -> RemovedPlate:
    project = lock_project(session, project_id)

    if project.state != ProjectState.OPEN:
        raise ConflictError("This project isn't open any more.", code=ItemRefusal.NOT_OPEN)

    project.check_version(version)
    row = find_plate(session, project_id, plate_id)

    if row is None or row.is_removed:
        raise NotFoundError("This plate isn't in the project any more.")

    check_removable(session, project, plate_id)
    write_removed(session, project, row, is_removed=True)

    known = imports.plate_requirements(session, [plate_id]).get(plate_id)
    model = model_item(project.model_id, model_name(session, project.model_id))
    value = plate_value(project_id, plate_id)

    if known is not None and known.slicer_plate_id is not None:
        number = known.slicer_plate_id
        sentence = t"Removed plate {number} of {model} from the project"
    else:
        plate = NamePart("a deleted plate" if known is None else known.name)
        sentence = t"Removed {plate} of {model} from the project"

    event_id = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="project.plate_removed",
            target_type=PROJECT,
            target_id=project_id,
            sentence=sentence,
            detail=plate_detail(row, is_removed=False),
            changes=plate_changes(row, is_removed=True),
            facts={
                "model_id": str(project.model_id),
                "plate_id": str(plate_id),
                # Undo compares it: copies can be added after the plate was put back.
                "copies": row.copies,
            },
            undo=UndoRule(possible=True, depends_on=(value,)),
            ends_undo={value: CHANGED_SINCE},
        ),
    )

    return RemovedPlate(version=project.version, event_id=event_id)


def find_plate(session: Session, project_id: UUID, plate_id: UUID) -> ProjectPlateRow | None:
    return session.scalars(
        select(ProjectPlateRow)
        .where(ProjectPlateRow.project_id == project_id, ProjectPlateRow.plate_id == plate_id)
        .execution_options(populate_existing=True)
    ).one_or_none()


def check_removable(session: Session, project: ProjectRow, plate_id: UUID) -> None:
    run_ids = run_ids_of(session, project.id, plate_id)

    has_prints = (
        printer.attempts_for_runs(session, run_ids)
        or prints_of_project(
            printer.unsettled_prints(session), project, run_ids=run_ids, plate_ids=[plate_id]
        )
        or has_print_of_plate(session, project, [plate_id])
    )

    if has_prints:
        raise ConflictError(
            "This plate is printing or printed, so it stays.", code=ItemRefusal.HAS_PRINTS
        )

    others = session.scalar(
        select(func.count())
        .select_from(ProjectPlateRow)
        .where(
            ProjectPlateRow.project_id == project.id,
            ProjectPlateRow.plate_id != plate_id,
            ProjectPlateRow.is_removed.is_(False),
        )
    )

    if not others:
        raise ConflictError(
            "This is the only plate. Stop the project instead.", code=ItemRefusal.ONLY_PLATE
        )


def write_removed(
    session: Session, project: ProjectRow, row: ProjectPlateRow, *, is_removed: bool
) -> None:
    row.is_removed = is_removed
    # A new version, so that another device doesn't change a list it hasn't seen.
    project.updated_at = utc_now()
    session.flush()


def plate_detail(row: ProjectPlateRow, *, is_removed: bool) -> str:
    return "Removed." if is_removed else f"{counted(row.copies, 'print')}."


def plate_changes(row: ProjectPlateRow, *, is_removed: bool) -> dict[str, Any]:
    old, new = (row.copies, 0) if is_removed else (0, row.copies)

    return {"prints": change(old, new)}
