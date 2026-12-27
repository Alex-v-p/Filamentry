"""Stopping a project and opening it again (D5, "Stop this project").

Stopping changes what is planned, never a print: one that runs goes on, and one that waits for its
result keeps its filament until the owner confirms it. Services never commit.
"""

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.imports import service as imports
from filamentry.planner.contracts import (
    ItemRefusal,
    KeptPrint,
    ProjectState,
    StoppedProject,
    StopPreview,
)
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.projects import (
    PROJECT,
    STILL_RESERVED,
    find_project,
    has_print_of_plate,
    lock_project,
    model_item,
    model_name,
    plate_ids_of,
    prints_of_project,
    run_ids_of,
)
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintEnd, UnsettledPrint
from filamentry.spools import service as spools
from filamentry.spools.run_outcomes import GivenUpAsked


def preview_stop(session: Session, project_id: UUID) -> StopPreview:
    """What stopping would do now. Changes nothing."""
    project = find_project(session, project_id)
    _require_open(project)

    return _preview(session, project)


def stop_project(
    session: Session, actor: Actor, project_id: UUID, *, version: int
) -> StoppedProject:
    """Takes the project off the planning list, with everything it has kept as it is."""
    project = lock_project(session, project_id)
    _require_open(project)
    project.check_version(version)

    done = _preview(session, project)
    _free_what_has_not_started(session, actor, project)

    project.state = ProjectState.STOPPED
    project.stopped_at = utc_now()
    session.flush()

    what = model_item(project.model_id, model_name(session, project.model_id))
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="project.stopped",
            target_type=PROJECT,
            target_id=project.id,
            sentence=t"Stopped {what}",
            detail="What is printed stays." if done.has_prints else "Nothing was printed yet.",
            changes={"state": change(ProjectState.OPEN, ProjectState.STOPPED)},
            facts={
                "model_id": str(project.model_id),
                "freed_g": str(done.freed_g),
                "kept_g": str(done.kept_g),
            },
        ),
    )

    return StoppedProject(version=project.version, done=done)


def open_project_again(session: Session, actor: Actor, project_id: UUID, *, version: int) -> int:
    """Open and not planned: nothing is reserved. The rest is as it was. Returns the version."""
    project = lock_project(session, project_id)

    if project.state != ProjectState.STOPPED:
        raise ConflictError("This project isn't stopped any more.", code=ItemRefusal.NOT_STOPPED)

    project.check_version(version)
    name = model_name(session, project.model_id)

    if name is None:
        raise ConflictError(
            "The model of this project was deleted, so it can't be opened again.",
            code=ItemRefusal.MODEL_GONE,
        )

    project.state = ProjectState.OPEN
    project.stopped_at = None
    session.flush()

    what = model_item(project.model_id, name)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="project.opened_again",
            target_type=PROJECT,
            target_id=project.id,
            sentence=t"Opened {what} again",
            changes={"state": change(ProjectState.STOPPED, ProjectState.OPEN)},
            facts={"model_id": str(project.model_id)},
        ),
    )

    return project.version


def answer_given_up(session: Session, asked: GivenUpAsked) -> None:
    """A print can be unlinked or removed after its project was stopped. Nobody prints it again."""
    state = session.scalar(
        select(ProjectRow.state)
        .join(RunRow, RunRow.project_id == ProjectRow.id)
        .where(RunRow.id == asked.planned_run_id)
    )

    if state == ProjectState.STOPPED:
        asked.given_up.add(asked.planned_run_id)


def _require_open(project: ProjectRow) -> None:
    if project.state != ProjectState.OPEN:
        raise ConflictError("This project isn't open any more.", code=ItemRefusal.NOT_OPEN)


def _preview(session: Session, project: ProjectRow) -> StopPreview:
    run_ids = run_ids_of(session, project.id)
    attempts = printer.attempts_for_runs(session, run_ids)
    started = {one.planned_run_id for one in attempts}
    freed_runs = 0
    freed_g = kept_g = Decimal(0)

    for run_id, reservations in spools.reservations_for_runs(session, run_ids).items():
        grams = [one.line.reserved_g for one in reservations if one.state in STILL_RESERVED]

        if run_id in started:
            kept_g += sum(grams)
        elif grams:
            freed_g += sum(grams)
            freed_runs += 1

    # One that is confirmed is done: only the others go on after the project is stopped.
    plate_ids = plate_ids_of(session, project.id)
    going_on = prints_of_project(
        printer.unsettled_prints(session), project, run_ids=run_ids, plate_ids=plate_ids
    )

    return StopPreview(
        version=project.version,
        prints_freed=freed_runs,
        freed_g=freed_g,
        kept_g=kept_g,
        kept=_kept_prints(session, going_on),
        has_prints=bool(attempts or going_on) or has_print_of_plate(session, project, plate_ids),
    )


def _kept_prints(session: Session, prints: Sequence[UnsettledPrint]) -> tuple[KeptPrint, ...]:
    """In the order in which they started."""
    plate_ids = {one.plate_id for one in prints if one.plate_id is not None}
    plates = imports.plate_requirements(session, sorted(plate_ids))

    return tuple(
        KeptPrint(
            plate_name=plates[one.plate_id].name if one.plate_id in plates else one.name,
            is_printing=one.end is not PrintEnd.ENDED,
        )
        for one in prints
    )


def _free_what_has_not_started(session: Session, actor: Actor, project: ProjectRow) -> None:
    """The one place where a stopped project leaves the accepted plan.

    There are no plans yet, so only the filament comes free here. The slices that build the plan
    also take these prints out of it here, and finish a plan that has none left.
    """
    run_ids = run_ids_of(session, project.id)
    started = {one.planned_run_id for one in printer.attempts_for_runs(session, run_ids)}
    waiting = [run_id for run_id in run_ids if run_id not in started]

    if waiting:
        spools.replace_reservations(session, actor, release_runs=waiting, reserve=[])
