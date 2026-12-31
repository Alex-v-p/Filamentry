"""What everything that changes a project shares: its lock, its name and its plates' values."""

from collections.abc import Collection, Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import LinkedItem, NamePart
from filamentry.core.errors import NotFoundError
from filamentry.library import service as library
from filamentry.planner import plan_store
from filamentry.planner.contracts import ProjectState
from filamentry.planner.models import ProjectPlateRow, ProjectRow, RunRow
from filamentry.printer import service as printer
from filamentry.printer.contracts import AttemptOrigin, AttemptSummary, UnsettledPrint
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationState

# What the history calls a project of the planner.
PROJECT = "print_project"

# A reservation in one of these keeps filament.
STILL_RESERVED = (ReservationState.HELD, ReservationState.AWAITING_SETTLEMENT)


def find_project(session: Session, project_id: UUID) -> ProjectRow:
    """Unlocked, for a preview."""
    project = session.get(ProjectRow, project_id, populate_existing=True)

    if project is None:
        raise NotFoundError("This project does not exist.")

    return project


def lock_model(session: Session, model_id: UUID, *, also_runs: Collection[UUID] = ()) -> None:
    """Before a change of the model's projects: so adding, stopping and deleting take turns.

    The planner's own lock goes first, then the planned prints and their spools, and the model
    last, in the lock order of the architecture. A print is linked under the lock of its planned
    print, so whoever has this sees every link. ``also_runs``: other planned prints of which the
    caller moves the filament afterwards.
    """
    plan_store.lock_planner(session)
    run_ids = session.scalars(
        select(RunRow.id)
        .join(ProjectRow, ProjectRow.id == RunRow.project_id)
        .where(ProjectRow.model_id == model_id, ProjectRow.state == ProjectState.OPEN)
    ).all()
    spools.lock_for_settlements(session, {*run_ids, *also_runs}, [])
    library.lock_models_of_prints(session, model_ids=[model_id])


def lock_project(
    session: Session, project_id: UUID, *, also_runs: Collection[UUID] = ()
) -> ProjectRow:
    plan_store.lock_planner(session)
    project = session.get(ProjectRow, project_id, with_for_update=True, populate_existing=True)

    if project is None:
        raise NotFoundError("This project does not exist.")

    lock_model(session, project.model_id, also_runs={*run_ids_of(session, project_id), *also_runs})

    return project


def run_ids_of(session: Session, project_id: UUID, plate_id: UUID | None = None) -> list[UUID]:
    """The planned prints of the project, or only those of one plate."""
    query = select(RunRow.id).where(RunRow.project_id == project_id)

    if plate_id is not None:
        query = query.where(RunRow.plate_id == plate_id)

    return list(session.scalars(query))


def plate_ids_of(session: Session, project_id: UUID) -> set[UUID]:
    """Without those that were removed from the project."""
    return set(
        session.scalars(
            select(ProjectPlateRow.plate_id).where(
                ProjectPlateRow.project_id == project_id, ProjectPlateRow.is_removed.is_(False)
            )
        )
    )


def prints_of_project(
    prints: Iterable[UnsettledPrint],
    project: ProjectRow,
    *,
    run_ids: Collection[UUID],
    plate_ids: Collection[UUID],
) -> list[UnsettledPrint]:
    """Those that are one of its planned prints, or that were linked to one of its plates only.

    ASSUMPTION(plate-only-link): the owner links a print to a plate and not to a planned print, so
    a print of a plate that began while the project was open counts as a print of the project. Of
    two projects that were open then, nobody knows which one it was for, so it counts for both. It
    fills no planned print: that keeps its own reservation (D6, route 43).
    """
    return [
        one
        for one in prints
        if one.planned_run_id in run_ids
        or (one.planned_run_id is None and one.plate_id in plate_ids and _is_during(one, project))
    ]


def _is_during(one: UnsettledPrint, project: ProjectRow) -> bool:
    """A sample print is on the clock of the recording, which says nothing about the project."""
    moment = one.started_at or one.seen_running_until or one.ended_by

    return one.is_demo or moment is None or _was_open(project, moment)


def _was_open(project: ProjectRow, moment: datetime) -> bool:
    closed_at = project.finished_at or project.stopped_at

    return project.created_at <= moment and (closed_at is None or moment <= closed_at)


def has_print_of_plate(session: Session, project: ProjectRow, plate_ids: Collection[UUID]) -> bool:
    """Whether a print of the project was linked to one of these plates only, also when all about
    it is confirmed. By the same rule as ``prints_of_project``.

    An imported print is from before the app. A sample print goes by when the app first saw it.
    """
    return any(
        one.planned_run_id is None
        and one.origin is not AttemptOrigin.IMPORTED
        and _was_open(project, _began_at(one))
        for one in printer.attempts_for_plates(session, plate_ids)
    )


def _began_at(one: AttemptSummary) -> datetime:
    if one.simulated:
        return one.recorded_at

    return one.started_at or one.ended_after or one.ended_by or one.recorded_at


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
