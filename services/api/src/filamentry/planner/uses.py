"""What is on the planning list, and what the planner knows about a model."""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.planner.contracts import (
    ListedPlate,
    ListedPrint,
    ModelInPlan,
    PlanFacts,
    PlanItem,
    ProjectProgress,
    ProjectsShown,
    ProjectState,
)
from filamentry.planner.items import read_spool
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, ProjectRow, RunRow
from filamentry.planner.projects import STILL_RESERVED, prints_of_project
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintEnd
from filamentry.spools import service as spools

_IS_OPEN = ProjectRow.state == "open"


def plan_facts(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, PlanFacts]:
    """What the accepted plan says per model. Empty until the planner has plans."""
    return {}


# --- The planning list ----------------------------------------------------------------------------


def list_items(
    session: Session, *, shown: ProjectsShown = ProjectsShown.OPEN, limit: int, offset: int
) -> tuple[list[PlanItem], int]:
    """The open or the finished and stopped projects, newest first, and how many there are."""
    is_shown = _IS_OPEN if shown is ProjectsShown.OPEN else ~_IS_OPEN
    closed_at = func.coalesce(ProjectRow.finished_at, ProjectRow.stopped_at)
    newest = ProjectRow.created_at if shown is ProjectsShown.OPEN else closed_at
    total = session.scalar(select(func.count()).select_from(ProjectRow).where(is_shown)) or 0
    projects = session.scalars(
        select(ProjectRow)
        .where(is_shown)
        .order_by(newest.desc(), ProjectRow.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    project_ids = [project.id for project in projects]

    names = {
        model.id: model.name
        for model in library.model_summaries(
            session, list({project.model_id for project in projects})
        )
    }
    plates = _plates_of(session, project_ids)
    progress = _progress_of(session, projects, plates)

    return [
        PlanItem(
            project_id=project.id,
            version=project.version,
            model_id=project.model_id,
            model_name=names.get(project.model_id),
            sets=project.sets,
            added_at=project.created_at,
            state=ProjectState(project.state),
            closed_at=project.finished_at or project.stopped_at,
            plates=tuple(plates[project.id]),
            progress=progress[project.id],
        )
        for project in projects
    ], total


def _progress_of(
    session: Session, projects: Sequence[ProjectRow], plates: Mapping[UUID, Sequence[ListedPlate]]
) -> dict[UUID, ProjectProgress]:
    # Also those of removed plates: they can still hold filament.
    runs: defaultdict[UUID, list[UUID]] = defaultdict(list)

    for run_id, project_id in session.execute(
        select(RunRow.id, RunRow.project_id).where(
            RunRow.project_id.in_([project.id for project in projects])
        )
    ):
        assert project_id is not None  # noqa: S101 - found by its project
        runs[project_id].append(run_id)

    all_runs = [run_id for run_ids in runs.values() for run_id in run_ids]
    reserved = {
        run_id
        for run_id, held in spools.reservations_for_runs(session, all_runs).items()
        if any(one.state in STILL_RESERVED for one in held)
    }
    unsettled = printer.unsettled_prints(session) if projects else []
    found: dict[UUID, ProjectProgress] = {}

    for project in projects:
        prints = prints_of_project(
            unsettled,
            project,
            run_ids=runs[project.id],
            plate_ids={plate.plate_id for plate in plates.get(project.id, ())},
        )
        found[project.id] = ProjectProgress(
            is_printing=any(one.end is not PrintEnd.ENDED for one in prints),
            has_print_to_confirm=any(one.end is PrintEnd.ENDED for one in prints),
            # One that waits for its result only, with all grams known, holds nothing.
            holds_filament=any(not one.usage_confirmed or one.filaments for one in prints)
            or not reserved.isdisjoint(runs[project.id]),
        )

    return found


def _plates_of(session: Session, project_ids: Sequence[UUID]) -> dict[UUID, list[ListedPlate]]:
    rows = session.scalars(
        select(ProjectPlateRow)
        .where(ProjectPlateRow.project_id.in_(project_ids), ProjectPlateRow.is_removed.is_(False))
        .order_by(ProjectPlateRow.project_id, ProjectPlateRow.position)
    ).all()
    known = imports.plate_requirements(session, sorted({row.plate_id for row in rows}))
    prints = _prints_of(session, project_ids)
    found: defaultdict[UUID, list[ListedPlate]] = defaultdict(list)

    for row in rows:
        plate = known.get(row.plate_id)
        found[row.project_id].append(
            ListedPlate(
                plate_id=row.plate_id,
                name=None if plate is None else plate.name,
                number=None if plate is None else plate.slicer_plate_id,
                # A higher copy is no longer asked for (``items._add_runs``).
                prints=tuple(
                    one
                    for one in prints[row.project_id, row.plate_id]
                    if one.copy_number <= row.copies
                ),
            )
        )

    return found


def _prints_of(
    session: Session, project_ids: Sequence[UUID]
) -> dict[tuple[UUID, UUID], list[ListedPrint]]:
    """By project and plate, in the order of the copies."""
    runs = session.scalars(
        select(RunRow)
        .where(RunRow.project_id.in_(project_ids))
        .order_by(RunRow.copy_number, RunRow.try_number)
    ).all()
    started = _started(session, [run.id for run in runs])
    found: defaultdict[tuple[UUID, UUID], list[ListedPrint]] = defaultdict(list)

    for run in runs:
        assert run.project_id is not None  # noqa: S101 - found by its project
        found[run.project_id, run.plate_id].append(
            ListedPrint(
                run_id=run.id,
                copy_number=run.copy_number,
                is_demo=run.is_demo,
                is_waiting=run.id not in started,
                spools=tuple(read_spool(one) for one in run.chosen_spools),
            )
        )

    return found


def _started(session: Session, run_ids: Sequence[UUID]) -> set[UUID]:
    """The planned prints that have a print, whatever became of it."""
    return {
        attempt.planned_run_id
        for attempt in printer.attempts_for_runs(session, run_ids)
        if attempt.planned_run_id is not None
    }


# --- What stands in the way of a model ------------------------------------------------------------


def uses_of(session: Session, model_ids: Collection[UUID]) -> dict[UUID, ModelInPlan]:
    """Per model the facts apart, for archiving, deleting and "already in your plan"."""
    wanted = list(dict.fromkeys(model_ids))
    projects: defaultdict[UUID, list[UUID]] = defaultdict(list)

    for project_id, model_id in session.execute(
        select(ProjectRow.id, ProjectRow.model_id)
        .where(_IS_OPEN, ProjectRow.model_id.in_(wanted))
        .order_by(ProjectRow.created_at, ProjectRow.id)
    ):
        projects[model_id].append(project_id)

    waiting = _waiting_per_model(session, wanted)
    planned = plan_facts(session, wanted)
    printing = _models_printing(session)

    return {
        model_id: ModelInPlan(
            open_project_ids=tuple(projects[model_id]),
            prints_waiting=waiting.get(model_id, 0),
            is_planned=model_id in planned,
            is_printing=model_id in printing,
        )
        for model_id in wanted
    }


def are_planned(
    session: Session, *, plate_ids: Collection[UUID], revision_ids: Collection[UUID]
) -> bool:
    """Whether an open project, or a planned print outside any project, has one of these.

    The planned prints of a removed plate count too: Undo puts that plate back in the project, and
    can't when the plate itself is gone.
    """
    is_open_run = or_(RunRow.project_id.is_(None), _IS_OPEN)
    found = (
        select(ProjectRow.id)
        .join(ProjectPlateRow, ProjectPlateRow.project_id == ProjectRow.id)
        .where(
            _IS_OPEN, ProjectPlateRow.plate_id.in_(plate_ids), ProjectPlateRow.is_removed.is_(False)
        ),
        select(ProjectRow.id)
        .join(ProjectPartRow, ProjectPartRow.project_id == ProjectRow.id)
        .where(_IS_OPEN, ProjectPartRow.revision_id.in_(revision_ids)),
        select(RunRow.id)
        .outerjoin(ProjectRow, ProjectRow.id == RunRow.project_id)
        .where(is_open_run, RunRow.plate_id.in_(plate_ids)),
    )

    return any(session.scalar(query.limit(1)) is not None for query in found)


def were_planned_since(session: Session, plate_ids: Collection[UUID], since: datetime) -> bool:
    """Whether one of these plates got a planned print after this moment, that is still open.

    Also of a removed plate: Undo brings its prints back, chosen by the figures of that time.
    """
    is_open_run = or_(RunRow.project_id.is_(None), _IS_OPEN)
    found = session.scalar(
        select(RunRow.id)
        .outerjoin(ProjectRow, ProjectRow.id == RunRow.project_id)
        .where(is_open_run, RunRow.plate_id.in_(plate_ids), RunRow.created_at >= since)
        .limit(1)
    )

    return found is not None


def _waiting_per_model(session: Session, model_ids: Collection[UUID]) -> dict[UUID, int]:
    rows = session.execute(
        select(RunRow.id, ProjectRow.model_id)
        .join(ProjectRow, ProjectRow.id == RunRow.project_id)
        .join(
            ProjectPlateRow,
            and_(
                ProjectPlateRow.project_id == RunRow.project_id,
                ProjectPlateRow.plate_id == RunRow.plate_id,
                RunRow.copy_number <= ProjectPlateRow.copies,
            ),
        )
        .where(
            _IS_OPEN,
            ProjectPlateRow.is_removed.is_(False),
            ProjectRow.model_id.in_(model_ids),
        )
    ).all()
    started = _started(session, [run_id for run_id, _ in rows])
    waiting: defaultdict[UUID, int] = defaultdict(int)

    for run_id, model_id in rows:
        waiting[model_id] += run_id not in started

    return waiting


def _models_printing(session: Session) -> set[UUID]:
    """The model of the plate, and those of every part that is known to be on it."""
    running = [one for one in printer.unsettled_prints(session) if one.end is not PrintEnd.ENDED]
    plate_ids = [one.plate_id for one in running if one.plate_id is not None]
    revision_ids = sorted({revision_id for one in running for revision_id in one.revision_ids})
    of_plates = imports.models_of_plates(session, plate_ids) if plate_ids else {}
    refs = library.revision_refs(session, revision_ids) if revision_ids else {}

    return {*of_plates.values(), *(ref.model_id for ref in refs.values())}
