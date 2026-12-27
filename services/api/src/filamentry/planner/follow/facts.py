"""What is known now about the accepted plan and the printer it is for, read once per question.

Nothing here is stored or decided: ``forecast`` makes times of it, and the page shows it.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import cached_property
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import EstimateState, PlateRequirement
from filamentry.planner import plan_store
from filamentry.planner.follow.spoken_ends import ends_said
from filamentry.planner.models import ProjectPlateRow, ProjectRow, RunRow
from filamentry.planner.plan_contracts import (
    EndKnownFrom,
    FitAnswer,
    LinkKind,
    PlanRun,
    StoredPlan,
)
from filamentry.planner.plan_models import (
    ApprovalRow,
    FitAnswerRow,
    PlateLinkRow,
    ProjectRevisionRow,
)
from filamentry.printer import service as printer
from filamentry.printer.contracts import (
    ActiveAttempt,
    AttemptState,
    AttemptSummary,
    PrintEnd,
    SourceKind,
    SourceState,
    UnsettledPrint,
)


@dataclass(frozen=True)
class OpenPrint:
    """A print that runs, or ended while something of it isn't confirmed yet."""

    print: UnsettledPrint
    # It has ended for the plan: seen, said by the owner, or its estimate is over.
    has_ended: bool
    # Of a running print None means that nobody knows.
    ends_at: datetime | None
    end_known_from: EndKnownFrom | None
    progress_pct: float | None

    @property
    def attempt_id(self) -> UUID:
        return self.print.attempt_id


@dataclass(frozen=True)
class StartedRun:
    """A plate of the plan that has a print."""

    run: PlanRun
    attempt: AttemptSummary
    # None once it is confirmed with all of its grams.
    open_print: OpenPrint | None
    has_ended: bool
    starts_at: datetime | None
    ends_at: datetime | None


@dataclass(frozen=True)
class _Gates:
    """What a plate waits for, by the row of the plate in its project."""

    links: Sequence[PlateLinkRow]
    plate_rows: Mapping[tuple[UUID, UUID], ProjectPlateRow]
    runs_that_fit: frozenset[UUID]


class PlanNow:
    """The accepted plan with everything it is compared with. Reads, and takes no lock."""

    def __init__(self, session: Session, plan: StoredPlan) -> None:
        self.session = session
        self.plan = plan
        self.source: SourceState = printer.source_state(session)
        self.now = self.source.now
        # Another source than it was made for: the sample plan keeps its dates and asks nothing.
        self.is_followed = not plan.is_demo or self.source.kind is SourceKind.DEMO

    # --- Prints ---

    @cached_property
    def open_prints(self) -> tuple[OpenPrint, ...]:
        """On the printer that is followed, or logged by hand. The oldest first."""
        active = {one.attempt_id: one for one in printer.active_attempts(self.session)}
        found = [one for one in printer.unsettled_prints(self.session) if self._counts(one, active)]
        said = ends_said(self.session, [one.attempt_id for one in found])
        durations = self._durations_of(found)

        return tuple(
            self._open_print(
                one,
                active.get(one.attempt_id),
                said=said.get(one.attempt_id),
                duration_s=durations.get(one.attempt_id),
            )
            for one in found
        )

    @cached_property
    def running(self) -> tuple[OpenPrint, ...]:
        return tuple(one for one in self.open_prints if not one.has_ended)

    @cached_property
    def attempts(self) -> dict[UUID, AttemptSummary]:
        """The print of each planned print that has one."""
        found = printer.attempts_for_runs(self.session, [one.run_id for one in self.plan.runs])

        return {one.planned_run_id: one for one in found if one.planned_run_id is not None}

    @cached_property
    def started(self) -> tuple[StartedRun, ...]:
        """In the order in which they really started."""
        open_prints = {one.attempt_id: one for one in self.open_prints}
        found = [
            _started_run(run, self.attempts[run.run_id], open_prints)
            for run in self.plan.runs
            if run.run_id in self.attempts
        ]

        return tuple(sorted(found, key=_when_it_started))

    # --- Plates ---

    @cached_property
    def to_print(self) -> tuple[PlanRun, ...]:
        """In the order of the plan, without a print yet. What was taken off the planning list, or
        belongs to a stopped project, isn't printed any more."""
        return tuple(
            run
            for run in self.plan.runs
            if run.place is not None
            and run.run_id not in self.attempts
            and self._is_still_wanted(run)
        )

    @cached_property
    def rows(self) -> dict[UUID, RunRow]:
        found = self.session.scalars(
            select(RunRow).where(RunRow.id.in_([one.run_id for one in self.plan.runs]))
        )

        return {row.id: row for row in found}

    @cached_property
    def projects(self) -> dict[UUID, ProjectRow]:
        wanted = {one.project_id for one in self.plan.runs if one.project_id is not None}
        found = self.session.scalars(select(ProjectRow).where(ProjectRow.id.in_(wanted)))

        return {row.id: row for row in found}

    @cached_property
    def plates(self) -> dict[UUID, PlateRequirement]:
        """With the figures they have now, which can differ from those of the plan."""
        return imports.plate_requirements(
            self.session, sorted({one.plate_id for one in self.plan.runs})
        )

    def plate_row(self, run: PlanRun) -> ProjectPlateRow | None:
        if run.project_id is None:
            return None

        return self._gates.plate_rows.get((run.project_id, run.plate_id))

    def waits_for_slice(self, run: PlanRun) -> bool:
        """The repeat after a fit check, until its new slice is there."""
        return run.is_placeholder and not self._has_new_current_figures(run)

    def has_the_figures_of_the_plan(self, run: PlanRun) -> bool:
        """False: they aren't current any more, or others came. Its end then isn't sure."""
        if run.run_id in self._approved_with_figures:
            return True

        plate = self.plates.get(run.plate_id)

        if run.is_placeholder or plate is None or plate.state is None:
            return False

        if plate.holds_older_version and run.project_id not in self._older_allowed:
            return False

        return plate.state.state is EstimateState.CURRENT and plate.estimate_id == run.estimate_id

    def _has_new_current_figures(self, run: PlanRun) -> bool:
        plate = self.plates.get(run.plate_id)

        return (
            plate is not None
            and plate.state is not None
            and plate.state.state is EstimateState.CURRENT
            and plate.estimate_id != run.estimate_id
        )

    # --- Waiting for another plate ---

    def fit_check_before(self, run: PlanRun) -> UUID | None:
        """The planned print whose fit isn't answered yet, while this one waits for it."""
        for before in self._before(run, LinkKind.FIT):
            if before.run_id not in self._gates.runs_that_fit:
                return before.run_id

        return None

    def waiting_for(self, run: PlanRun) -> set[UUID]:
        """Every planned print that comes after this one, also by way of others."""
        found = {run.run_id}
        grows = True

        while grows:
            more = {
                other.run_id
                for other in self.plan.runs
                if other.run_id not in found
                and any(before.run_id in found for before in self._before(other))
            }
            grows = bool(more)
            found |= more

        return found - {run.run_id}

    def _before(self, run: PlanRun, kind: LinkKind | None = None) -> list[PlanRun]:
        row = self.plate_row(run)

        if row is None:
            return []

        before_ids = {
            link.before_id
            for link in self._gates.links
            if link.after_id == row.id and kind in (None, link.kind)
        }

        return [
            other
            for other in self.plan.runs
            if other.place is not None
            and (other_row := self.plate_row(other)) is not None
            and other_row.id in before_ids
        ]

    # --- Reading ---

    @cached_property
    def _gates(self) -> _Gates:
        project_ids = list(self.projects)
        rows = self.session.scalars(
            select(ProjectPlateRow).where(ProjectPlateRow.project_id.in_(project_ids))
        ).all()
        links = self.session.scalars(
            select(PlateLinkRow).where(PlateLinkRow.after_id.in_([row.id for row in rows]))
        ).all()
        # One good piece that fits is enough to go on.
        fits = self.session.scalars(
            select(FitAnswerRow.run_id).where(
                FitAnswerRow.project_id.in_(project_ids), FitAnswerRow.answer == FitAnswer.FITS
            )
        )

        return _Gates(
            links=links,
            plate_rows={(row.project_id, row.plate_id): row for row in rows},
            runs_that_fit=frozenset(fits),
        )

    @cached_property
    def _approved_with_figures(self) -> frozenset[UUID]:
        """Printed in another filament, with figures of its own beside those of the plate."""
        return frozenset(
            self.session.scalars(
                select(ApprovalRow.run_id).where(
                    ApprovalRow.run_id.in_([one.run_id for one in self.plan.runs]),
                    ApprovalRow.estimate_id.is_not(None),
                )
            )
        )

    @cached_property
    def _older_allowed(self) -> frozenset[UUID]:
        """Projects in which the owner said "Print revision 1 anyway"."""
        return frozenset(
            self.session.scalars(
                select(ProjectRevisionRow.project_id).where(
                    ProjectRevisionRow.project_id.in_(list(self.projects)),
                    ProjectRevisionRow.may_be_printed.is_(True),
                )
            )
        )

    def _is_still_wanted(self, run: PlanRun) -> bool:
        if run.run_id not in self.rows:
            return False

        if run.project_id is None:
            return True

        project = self.projects.get(run.project_id)

        return project is not None and project.state == "open"

    def _counts(self, one: UnsettledPrint, active: Mapping[UUID, ActiveAttempt]) -> bool:
        """An own printer prints nothing of the demo, and another printer isn't the one of the
        plan."""
        if one.is_demo and self.source.kind is not SourceKind.DEMO:
            return False

        seen = active.get(one.attempt_id)

        return seen is None or seen.printer_id == self.source.printer_id

    def _durations_of(self, prints: Sequence[UnsettledPrint]) -> dict[UUID, int]:
        """How long each should take: by the plan, else by the current figures of its plate."""
        planned = {run.run_id: run.duration_s for run in self.plan.runs}
        plate_ids = sorted({one.plate_id for one in prints if one.plate_id is not None})
        plates = imports.plate_requirements(self.session, plate_ids) if plate_ids else {}
        found: dict[UUID, int] = {}

        for one in prints:
            duration_s = None if one.planned_run_id is None else planned.get(one.planned_run_id)
            plate = None if one.plate_id is None else plates.get(one.plate_id)

            if duration_s is None and plate is not None and not plate.estimate_stale:
                duration_s = plate.duration_s

            if duration_s is not None:
                found[one.attempt_id] = duration_s

        return found

    def _open_print(
        self,
        one: UnsettledPrint,
        active: ActiveAttempt | None,
        *,
        said: datetime | None,
        duration_s: int | None,
    ) -> OpenPrint:
        progress = None if active is None else active.progress_pct.value

        if one.end is PrintEnd.ENDED:
            return OpenPrint(one, True, one.ended_by, None, progress)

        reported = None if active is None else active.expected_finish_at

        # Paused, or without a fresh status, the last reported end says nothing.
        if one.end is PrintEnd.RUNNING and reported is not None and reported >= self.now:
            return OpenPrint(one, False, reported, EndKnownFrom.PRINTER, progress)

        estimated = (
            None
            if one.started_at is None or duration_s is None
            else one.started_at + timedelta(seconds=duration_s)
        )
        guesses = ((said, EndKnownFrom.OWNER), (estimated, EndKnownFrom.ESTIMATE))

        for ends_at, known_from in guesses:
            if ends_at is not None and ends_at > self.now:
                return OpenPrint(one, False, ends_at, known_from, progress)

        # Nobody watches a print that was written down, so it is over when its time is over. One
        # that the printer reported goes on until the printer, or without contact the owner, says.
        is_by_hand = printer.last_status_at(self.session, one.attempt_id) is None
        over_at = said or (estimated if is_by_hand else None)

        if over_at is not None and one.end is not PrintEnd.RUNNING:
            known_from = EndKnownFrom.OWNER if said is not None else EndKnownFrom.ESTIMATE

            return OpenPrint(one, True, over_at, known_from, progress)

        return OpenPrint(one, False, None, None, progress)


def read_plan_now(session: Session) -> PlanNow | None:
    """None: there is no accepted plan."""
    plan = plan_store.accepted_plan(session)

    return None if plan is None else PlanNow(session, plan)


def _started_run(
    run: PlanRun, attempt: AttemptSummary, open_prints: Mapping[UUID, OpenPrint]
) -> StartedRun:
    open_print = open_prints.get(attempt.attempt_id)
    has_ended = attempt.state is not AttemptState.RUNNING
    ends_at = attempt.ended_by

    if open_print is not None and not has_ended:
        has_ended = open_print.has_ended
        ends_at = open_print.ends_at

    return StartedRun(run, attempt, open_print, has_ended, attempt.started_at, ends_at)


def _when_it_started(one: StartedRun) -> tuple[float, int]:
    """One without a start goes by its end, and then by its place in the plan."""
    moment = one.starts_at or one.ends_at

    return (0 if moment is None else moment.timestamp(), one.run.place or 0)


def in_order(now: PlanNow) -> list[PlanRun]:
    """The plates as they are printed: what started took the place it had by then, and the others
    keep their order behind it."""
    ordered = [
        *(one.run for one in now.started if one.run.place is not None),
        *now.to_print,
    ]

    return [replace(run, place=place) for place, run in enumerate(ordered, start=1)]
