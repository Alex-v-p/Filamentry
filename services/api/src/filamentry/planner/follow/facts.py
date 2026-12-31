"""What is known now about the accepted plan and the printer it is for, read once per question.

Nothing here is stored or decided: ``forecast`` makes times of it, and the page shows it.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import cached_property
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import EstimateState, PlateRequirement
from filamentry.library import service as library
from filamentry.planner import plan_store
from filamentry.planner.builds.stored import STOPPED
from filamentry.planner.fit_rule import open_test, print_fits
from filamentry.planner.follow.plan_clock import is_on_other_clock
from filamentry.planner.follow.spoken_ends import SaidMoment, moments_said
from filamentry.planner.models import ProjectPlateRow, ProjectRow, RunRow
from filamentry.planner.plan_contracts import (
    EndKnownFrom,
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
    # On the clock of the plan. None: unknown.
    started_at: datetime | None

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
    # Per project and plate the print whose fit isn't answered. Without one that fits.
    open_tests: Mapping[tuple[UUID, UUID], UUID]


class PlanNow:
    """The accepted plan with everything it is compared with. Reads, and takes no lock."""

    def __init__(self, session: Session, plan: StoredPlan) -> None:
        self.session = session
        self.plan = plan
        self.source: SourceState = printer.source_state(session)
        self.now = self.source.now
        # Another source than it was made for: the sample plan keeps its dates and asks nothing.
        self.is_followed = not plan.is_demo or self.source.kind is SourceKind.DEMO
        # The owner's own plan, made while the times were those of another source. It stays accepted
        # with what it reserves, shows the times it was made with, and needs a new plan.
        self.needs_new_plan = self.is_followed and is_on_other_clock(plan, self.source.kind)

    # --- Prints ---

    @cached_property
    def open_prints(self) -> tuple[OpenPrint, ...]:
        """On the printer that is followed, or logged by hand. The oldest first."""
        active = {one.attempt_id: one for one in printer.active_attempts(self.session)}
        found = [one for one in printer.unsettled_prints(self.session) if self._counts(one, active)]
        said = moments_said(self.session, SaidMoment.ENDS, [one.attempt_id for one in found])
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
    def _starts_on_recording(self) -> dict[UUID, datetime]:
        """Own prints that were started from the plan while the recorded demo was on."""
        attempt_ids = {one.attempt_id for one in self.attempts.values()}

        return moments_said(self.session, SaidMoment.STARTED, attempt_ids)

    def on_plan_clock(
        self, attempt_id: UUID, started_at: datetime | None, moment: datetime | None
    ) -> datetime | None:
        """A moment of a print by the clock of the plan. ``started_at`` is that of the print."""
        on_recording = self._starts_on_recording.get(attempt_id)

        if on_recording is None or started_at is None or moment is None:
            return moment

        return on_recording + (moment - started_at)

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
            self._started_run(run, self.attempts[run.run_id], open_prints)
            for run in self.plan.runs
            if run.run_id in self.attempts
        ]

        return tuple(sorted(found, key=_when_it_started))

    # --- Plates ---

    @cached_property
    def to_print(self) -> tuple[PlanRun, ...]:
        """In the order of the plan, without a print yet. What was taken off the planning list, or
        belongs to a stopped project, isn't printed any more. A finished project keeps its plates:
        an optional one stands under Next, and the accepted plan never changes by itself, so others
        give spares until there is a new plan (D10)."""
        return tuple(
            run
            for run in self.plan.runs
            if run.place is not None
            and run.run_id not in self.attempts
            and self.is_still_wanted(run)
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

        if plate.holds_older_version and not self.may_print_older(run):
            return False

        return plate.state.state is EstimateState.CURRENT and plate.estimate_id == run.estimate_id

    def may_print_older(self, run: PlanRun) -> bool:
        """The owner said "Print revision 1 anyway" in this project."""
        return run.project_id in self._older_allowed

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
            if before.project_id is None:
                continue

            test_id = self._gates.open_tests.get((before.project_id, before.plate_id))

            if test_id is not None:
                planned = {one.run_id for one in self.plan.runs if one.place is not None}

                # A second try that is only in the next proposal has no place here.
                return test_id if test_id in planned else before.run_id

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

        return _Gates(
            links=links,
            plate_rows={(row.project_id, row.plate_id): row for row in rows},
            open_tests=self._open_tests(rows, links),
        )

    def _open_tests(
        self, rows: Sequence[ProjectPlateRow], links: Sequence[PlateLinkRow]
    ) -> dict[tuple[UUID, UUID], UUID]:
        """Of every print of a test, also one of an earlier plan."""
        test_ids = {link.before_id for link in links if link.kind == LinkKind.FIT}
        tests = {(row.project_id, row.plate_id) for row in rows if row.id in test_ids}
        runs: defaultdict[tuple[UUID, UUID], list[RunRow]] = defaultdict(list)

        for run in self.session.scalars(
            select(RunRow).where(
                RunRow.project_id.in_({project_id for project_id, _ in tests}),
                RunRow.plate_id.in_({plate_id for _, plate_id in tests}),
            )
        ):
            if run.project_id is not None and (run.project_id, run.plate_id) in tests:
                runs[run.project_id, run.plate_id].append(run)

        run_ids = sorted(run.id for of_test in runs.values() for run in of_test)
        attempts = {
            one.planned_run_id: one for one in printer.attempts_for_runs(self.session, run_ids)
        }
        answers: defaultdict[UUID, dict[UUID, str]] = defaultdict(dict)

        for answer in self.session.scalars(
            select(FitAnswerRow).where(FitAnswerRow.run_id.in_(run_ids))
        ):
            answers[answer.run_id][answer.part_id] = answer.answer

        refs = library.revision_refs(
            self.session,
            sorted({one.revision_id for print_ in attempts.values() for one in print_.contents}),
        )

        def part_of(revision_id: UUID) -> UUID | None:
            return refs[revision_id].part_id if revision_id in refs else None

        def fits(run: RunRow) -> bool:
            return print_fits(attempts.get(run.id), answers[run.id], part_of)

        found = {about: open_test(of_test, fits) for about, of_test in runs.items()}

        return {about: test.id for about, test in found.items() if test is not None}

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
        return frozenset(
            self.session.scalars(
                select(ProjectRevisionRow.project_id).where(
                    ProjectRevisionRow.project_id.in_(list(self.projects)),
                    ProjectRevisionRow.may_be_printed.is_(True),
                )
            )
        )

    def is_still_wanted(self, run: PlanRun) -> bool:
        if run.run_id not in self.rows:
            return False

        if run.project_id is None:
            return True

        project = self.projects.get(run.project_id)

        return project is not None and project.state != STOPPED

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

    def _started_run(
        self, run: PlanRun, attempt: AttemptSummary, open_prints: Mapping[UUID, OpenPrint]
    ) -> StartedRun:
        open_print = open_prints.get(attempt.attempt_id)
        has_ended = attempt.state is not AttemptState.RUNNING
        start = attempt.started_at
        ends_at = self.on_plan_clock(attempt.attempt_id, start, attempt.ended_by)

        if open_print is not None and not has_ended:
            has_ended = open_print.has_ended
            ends_at = open_print.ends_at

        return StartedRun(
            run,
            attempt,
            open_print,
            has_ended,
            self.on_plan_clock(attempt.attempt_id, start, start),
            ends_at,
        )

    def _open_print(
        self,
        one: UnsettledPrint,
        active: ActiveAttempt | None,
        *,
        said: datetime | None,
        duration_s: int | None,
    ) -> OpenPrint:
        progress = None if active is None else active.progress_pct.value
        started_at = self.on_plan_clock(one.attempt_id, one.started_at, one.started_at)

        if one.end is PrintEnd.ENDED:
            ended_at = self.on_plan_clock(one.attempt_id, one.started_at, one.ended_by)

            return OpenPrint(one, True, ended_at, None, progress, started_at)

        reported = None if active is None else active.expected_finish_at

        # Paused, or without a fresh status, the last reported end says nothing.
        if one.end is PrintEnd.RUNNING and reported is not None and reported >= self.now:
            return OpenPrint(one, False, reported, EndKnownFrom.PRINTER, progress, started_at)

        estimated = (
            None
            if started_at is None or duration_s is None
            else started_at + timedelta(seconds=duration_s)
        )
        guesses = ((said, EndKnownFrom.OWNER), (estimated, EndKnownFrom.ESTIMATE))

        for ends_at, known_from in guesses:
            if ends_at is not None and ends_at > self.now:
                return OpenPrint(one, False, ends_at, known_from, progress, started_at)

        # Nobody watches a print that was written down, so it is over when its time is over. One
        # that the printer reported goes on until the printer, or without contact the owner, says.
        is_by_hand = printer.last_status_at(self.session, one.attempt_id) is None
        over_at = said or (estimated if is_by_hand else None)

        if over_at is not None and one.end is not PrintEnd.RUNNING:
            known_from = EndKnownFrom.OWNER if said is not None else EndKnownFrom.ESTIMATE

            return OpenPrint(one, True, over_at, known_from, progress, started_at)

        return OpenPrint(one, False, None, None, progress, started_at)


def read_plan_now(session: Session) -> PlanNow | None:
    """None: there is no accepted plan."""
    plan = plan_store.accepted_plan(session)

    return None if plan is None else PlanNow(session, plan)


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
