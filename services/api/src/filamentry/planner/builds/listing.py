"""The projects page."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import ROUND_CEILING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports.contracts import EstimateState
from filamentry.planner import fit_checks, plan_store
from filamentry.planner import service as planner
from filamentry.planner.builds.counted import CountedPieces
from filamentry.planner.builds.plate_names import PlateNames
from filamentry.planner.builds.progress import ProjectStanding
from filamentry.planner.builds.row_status import status_of_print
from filamentry.planner.builds.stored import FINISHED, OPEN, STOPPED, is_demo_project
from filamentry.planner.contracts import MaterialState
from filamentry.planner.follow.forecast import forecast
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import (
    Forecast,
    ForecastRun,
    LeftOut,
    LeftOutBy,
    PlanLeftOutReason,
    RowStatus,
    StoredPlan,
)
from filamentry.planner.schemas_builds import (
    ProgressView,
    ProjectFilter,
    ProjectSort,
    ProjectStatus,
    ProjectsView,
    ProjectView,
)
from filamentry.spools import service as spools

_NEEDS_YOU = (
    ProjectStatus.PROBLEM,
    ProjectStatus.TO_CONFIRM,
    ProjectStatus.WAITS_FOR_FIT,
    # Only the owner can ask for the plan that has it.
    ProjectStatus.FITS_NOW,
)
_CLOSED = {FINISHED: ProjectStatus.FINISHED, STOPPED: ProjectStatus.STOPPED}

_REASONS = {
    PlanLeftOutReason.NO_ESTIMATE: "has no estimate",
    PlanLeftOutReason.NEEDS_NEW_SLICE: "needs a new slice",
    PlanLeftOutReason.OLD_ESTIMATE: "has an old estimate",
    PlanLeftOutReason.NOT_CONFIRMED: "has an estimate that isn't confirmed yet",
    PlanLeftOutReason.SPOOL_NOT_WEIGHED: "waits for a spool that was never weighed",
    PlanLeftOutReason.SPOOL_IN_USE: "waits for a spool that is in use",
    PlanLeftOutReason.NO_SPOOL: "has no spool of its filament",
    PlanLeftOutReason.DEADLINE: "doesn't fit before the deadline",
    PlanLeftOutReason.TOO_LITTLE_FILAMENT: "has too little filament",
    PlanLeftOutReason.NOT_FOUND: "got no place in time",
}


def list_projects(
    session: Session, *, shown: ProjectFilter, sort: ProjectSort, limit: int, offset: int
) -> ProjectsView:
    """The status is worked out for every open project, because the counts are over all of them."""
    projects = session.scalars(select(ProjectRow).execution_options(populate_existing=True)).all()
    opened = [one for one in projects if one.state == OPEN]
    closed = [one for one in projects if one.state != OPEN]
    reader = _Reader(session, projects)
    entries = [reader.entry(one) for one in opened]
    needs_you = [one for one in entries if one.view.status in _NEEDS_YOU]

    if shown is ProjectFilter.FINISHED:
        entries = [reader.entry(one) for one in closed]
    elif shown is ProjectFilter.NEEDS_YOU:
        entries = needs_you

    ordered = _in_order(entries, sort)

    return ProjectsView(
        items=[one.view for one in ordered[offset : offset + limit]],
        total=len(ordered),
        limit=limit,
        offset=offset,
        open=len(opened),
        needs_you=len(needs_you),
        finished=len(closed),
    )


@dataclass(frozen=True)
class _Entry:
    view: ProjectView
    created_at: datetime
    # None: it has no place in the accepted plan.
    place: int | None


def _in_order(entries: Sequence[_Entry], sort: ProjectSort) -> list[_Entry]:
    # The sort is stable, so within an order the newest goes first.
    newest = sorted(
        entries,
        key=lambda one: (one.view.closed_at or one.created_at, str(one.view.project_id)),
        reverse=True,
    )

    match sort:
        case ProjectSort.NEXT_PRINT:
            return sorted(newest, key=lambda one: (one.place is None, one.place or 0))
        case ProjectSort.NAME:
            return sorted(
                newest, key=lambda one: (one.view.name is None, (one.view.name or "").casefold())
            )
        case ProjectSort.DEADLINE:
            return sorted(
                newest,
                key=lambda one: (
                    one.view.deadline_at is None,
                    0 if one.view.deadline_at is None else one.view.deadline_at.timestamp(),
                ),
            )
        case ProjectSort.NEWEST:
            return newest


class _Reader:
    def __init__(self, session: Session, projects: Sequence[ProjectRow]) -> None:
        self._session = session
        self._names = PlateNames(session, projects)
        self._accepted = plan_store.accepted_plan(session)
        self._proposal = plan_store.open_proposal(session)
        self._forecast: Forecast | None = None if self._accepted is None else forecast(session)
        self._counted: dict[UUID, CountedPieces] = {}

    def _standing(self, project: ProjectRow) -> ProjectStanding:
        if project.model_id not in self._counted:
            self._counted[project.model_id] = CountedPieces.read(self._session, project.model_id)

        return ProjectStanding(self._session, project, self._counted[project.model_id])

    def entry(self, project: ProjectRow) -> _Entry:
        standing = self._standing(project)
        runs = {run.id: run for run in standing.runs}
        planned = [
            one
            for one in (() if self._forecast is None else self._forecast.runs)
            if one.run_id in runs
        ]
        following = min(
            (one for one in planned if not one.has_started and one.run_id not in standing.attempts),
            key=lambda one: one.place,
            default=None,
        )
        problem = self._problem(standing) if project.state == OPEN else None
        status = self._status(project, standing, problem, following)
        ends = max((one for one in planned if one.ends_at), key=_end, default=None)
        is_first = self._accepted is not None and self._accepted.first_project_id == project.id

        view = ProjectView(
            project_id=project.id,
            version=project.version,
            model_id=project.model_id,
            name=self._names.project_name(project.id),
            sets=project.sets,
            is_demo=is_demo_project(self._session, project.id),
            status=status,
            reason=None if problem is None else problem[1],
            proposal_id=None if problem is None else problem[0],
            progress=ProgressView.of(standing.progress()),
            next_print=(
                None
                if following is None
                else self._names.view(runs[following.run_id], standing.runs)
            ),
            next_start_at=None if following is None else following.starts_at,
            # Unknown as soon as one of its prints has no times.
            ends_at=(
                None
                if ends is None or any(one.ends_at is None for one in planned)
                else ends.ends_at
            ),
            end_is_tentative=any(one.ends_tentative for one in planned),
            deadline_at=project.deadline_at,
            closed_at=project.finished_at or project.stopped_at,
            is_first=is_first,
        )

        return _Entry(view, project.created_at, None if following is None else following.place)

    def _status(
        self,
        project: ProjectRow,
        standing: ProjectStanding,
        problem: tuple[UUID | None, str] | None,
        following: ForecastRun | None,
    ) -> ProjectStatus:
        """The first that applies (D5, "Project status")."""
        if project.state in _CLOSED:
            return _CLOSED[project.state]

        if problem is not None:
            return ProjectStatus.PROBLEM

        prints = {status_of_print(standing, [run]) for run in standing.runs}

        if RowStatus.TO_CONFIRM in prints:
            return ProjectStatus.TO_CONFIRM

        if fit_checks.waiting_for_owner(self._session, project):
            return ProjectStatus.WAITS_FOR_FIT

        if RowStatus.PRINTING in prints:
            return ProjectStatus.PRINTING

        if following is not None:
            return ProjectStatus.NEXT_PRINT

        return ProjectStatus.FITS_NOW if self._fits_now(standing) else ProjectStatus.NOT_PLANNED

    # --- A problem ---

    def _problem(self, standing: ProjectStanding) -> tuple[UUID | None, str] | None:
        """A plate that the planner left out. The open proposal is newer than the accepted plan."""
        for plan in (self._proposal, self._accepted):
            if plan is None:
                continue

            found = self._left_out(standing, plan)

            if found is not None:
                run, left_out = found
                is_proposal = plan is self._proposal

                return (plan.plan_id if is_proposal else None, self._reason(run, left_out))

            if any(one.run_id in {run.id for run in standing.runs} for one in plan.runs):
                return None

        return None

    def _left_out(
        self, standing: ProjectStanding, plan: StoredPlan
    ) -> tuple[RunRow, LeftOut] | None:
        runs = {run.id: run for run in standing.runs}

        for one in plan.runs:
            if one.run_id not in runs or one.run_id in standing.attempts or one.left_out is None:
                continue

            # Waiting for another plate follows from that plate's own problem.
            if (
                one.left_out.by is LeftOutBy.PLANNER
                and one.left_out.reason in _REASONS
                and not runs[one.run_id].is_left_out
            ):
                return runs[one.run_id], one.left_out

        return None

    def _reason(self, run: RunRow, left_out: LeftOut) -> str:
        plate = self._names.plates.get(run.plate_id)
        name = "A plate" if plate is None else plate.name
        assert left_out.reason is not None  # noqa: S101 - the planner always gives one

        if (
            left_out.reason is PlanLeftOutReason.TOO_LITTLE_FILAMENT
            and left_out.short_g is not None
        ):
            short = left_out.short_g.to_integral_value(ROUND_CEILING)
            found = (
                spools.list_stock(self._session, [left_out.spool_id]) if left_out.spool_id else []
            )
            about = f" on {found[0].label}" if found else ""
            at_least = "at least " if left_out.at_least else ""

            return f"{name} is {at_least}{short} g short{about}"

        return f"{name} {_REASONS[left_out.reason]}"

    # --- Not planned ---

    def _fits_now(self, standing: ProjectStanding) -> bool:
        """Whether everything that is still to print fits on what is free now, together."""
        waiting: dict[UUID, int] = {}

        for run in standing.runs:
            if run.id not in standing.attempts and not run.is_left_out:
                waiting[run.plate_id] = waiting.get(run.plate_id, 0) + 1

        needs = planner.model_needs(self._session, [standing.project.model_id]).get(
            standing.project.model_id
        )

        if not waiting or needs is None:
            return False

        plates = tuple(
            replace(one, times=waiting[one.plate.plate_id], is_optional=False)
            for one in needs.plates
            if one.plate is not None and one.plate.plate_id in waiting
        )

        # Only current figures can be planned.
        if len(plates) < len(waiting) or any(
            one.estimate_state is not EstimateState.CURRENT for one in plates
        ):
            return False

        asked = replace(
            needs, plates=plates, parts_without_plate=0, short_parts=(), pieces_not_counted=0
        )
        [verdict] = planner.check_needs(self._session, [asked], loaded_only=False)

        return verdict.state is MaterialState.FITS


def _end(run: ForecastRun) -> datetime:
    assert run.ends_at is not None  # noqa: S101 - the caller left those out
    return run.ends_at
