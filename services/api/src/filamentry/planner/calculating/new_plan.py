"""The answer of the engine as a plan of the owner: places, spools, times, and why something is
left out. It decides nothing itself."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports.contracts import EstimateState
from filamentry.planner.engine.calendar import Calendar, to_seconds
from filamentry.planner.engine.results import UNDECIDED_REASONS
from filamentry.planner.engine.types import (
    Blocker,
    BlockerKind,
    Level,
    PlannedRun,
    PlanResult,
    PlanStatus,
    Unplaced,
    UnplacedReason,
)
from filamentry.planner.follow.plan_clock import is_on_other_clock, with_clock
from filamentry.planner.plan_contracts import (
    Cause,
    LeftOut,
    LeftOutBy,
    NewPlan,
    PlanLeftOutReason,
    PlanLine,
    PlanMadeWith,
    PlanRun,
    PlanTotals,
)
from filamentry.planner.problem.basis import basis_of
from filamentry.planner.problem.book import RunInBook, Stage
from filamentry.planner.problem.build import PlanQuestion
from filamentry.spools import service as spools
from filamentry.spools.contracts import Reservation, ReservationState
from filamentry.spools.planning_stock import WhyNotNew

_ZERO = Decimal(0)


@dataclass(frozen=True)
class About:
    """What a plan is about, for its title and its page."""

    causes: tuple[Cause, ...]
    project_id: UUID | None = None
    plate_id: UUID | None = None
    calculation_id: UUID | None = None


def has_a_plan(result: PlanResult) -> bool:
    """False: a must rule on time stops a needed plate, so there is no plan at all (D5)."""
    return not any(blocker.blocks_everything for blocker in result.blockers)


def ran_out_of_time(result: PlanResult) -> bool:
    """Nothing was found, and nothing is proven impossible."""
    return result.status is PlanStatus.TIMED_OUT or (
        not result.planned
        and bool(result.unplaced)
        and all(item.reason in UNDECIDED_REASONS for item in result.unplaced)
    )


def is_proven(result: PlanResult) -> bool:
    return bool(result.levels) and all(level.proven for level in result.levels)


def late_s(result: PlanResult) -> int | None:
    """How much later than the deadlines, added up. None: there is none, or it is unknown."""
    for level in result.levels:
        if level.level is Level.SOFT_DEADLINES and isinstance(level.value, int):
            return level.value

    return None


def make_plan(
    session: Session, question: PlanQuestion, result: PlanResult, about: About
) -> NewPlan:
    runs = _Runs(session, question, result).all()

    return NewPlan(
        causes=with_clock(about.causes, question.source.kind, question.accepted),
        basis=basis_of(question),
        made_with=PlanMadeWith(question.settings_version, question.settings),
        totals=_totals(question, result, runs),
        runs=runs,
        is_proven=is_proven(result),
        is_demo=all(run.is_demo for run in runs) and bool(runs),
        draft_version=question.draft_version,
        draft=_draft_of(question),
        about_project_id=about.project_id,
        about_plate_id=about.plate_id,
        first_project_id=question.book.first_project_id,
        night_switches=question.night_switches,
        calculation_id=about.calculation_id,
    )


def _draft_of(question: PlanQuestion) -> dict[str, object]:
    """What the plan was made with. The pins of the accepted plan stand here too, because a pin
    belongs to a plan and to nothing else; "print this one first" has a place of its own."""
    gone = {str(run.run_id) for run in question.book.started_runs}

    return {
        name: value
        for name, value in question.wishes.as_stored().items()
        if not (value["kind"] == "pin" and value["run_id"] in gone)
    }


class _Runs:
    def __init__(self, session: Session, question: PlanQuestion, result: PlanResult) -> None:
        self._question = question
        self._result = result
        self._started = question.book.started_runs
        self._blockers = {
            run_id: blocker for blocker in result.blockers for run_id in blocker.run_ids
        }
        self._held = spools.reservations_for_runs(session, [run.run_id for run in self._started])
        self._accepted = {
            run.run_id: run for run in (question.accepted.runs if question.accepted else ())
        }

    def all(self) -> tuple[PlanRun, ...]:
        runs = [self._started_run(run, place) for place, run in enumerate(self._started, start=1)]

        for planned in sorted(self._result.planned, key=lambda one: one.position):
            runs.append(self._planned_run(planned, len(runs) + 1))

        unplaced = {UUID(item.run_id): item for item in self._result.unplaced}
        placed = {run.run_id for run in runs}

        for run in self._question.book.runs.values():
            if run.run_id not in placed:
                runs.append(self._left_out_run(run, unplaced.get(run.run_id)))

        return tuple(runs)

    def _base(self, run: RunInBook) -> PlanRun:
        figures = self._question.figures.get(run.run_id)

        return PlanRun(
            run_id=run.run_id,
            plate_id=run.plate_id,
            project_id=run.project_id,
            copy_number=run.copy_number,
            try_number=run.try_number,
            is_demo=run.is_demo,
            place=None,
            estimate_id=None if figures is None else figures.estimate_id,
            estimate_state=None if figures is None else figures.state,
            is_placeholder=figures is not None and figures.is_placeholder,
            duration_s=None if figures is None else figures.duration_s,
        )

    def _started_run(self, run: RunInBook, place: int) -> PlanRun:
        """With its real times, and with what it was planned with when it was in the plan."""
        attempt = run.attempt
        before = self._accepted.get(run.run_id)
        running = next(
            (
                one
                for one in self._question.bed.running
                if attempt is not None and one.attempt_id == attempt.attempt_id
            ),
            None,
        )
        ends_at = None if attempt is None else attempt.ended_by

        if running is not None:
            ends_at = running.ends_at

        return replace(
            self._base(run),
            place=place,
            had_started=True,
            starts_at=None if attempt is None else attempt.started_at,
            ends_at=ends_at,
            off_bed_at=None,
            estimate_id=None if before is None else before.estimate_id,
            estimate_state=None if before is None else before.estimate_state,
            duration_s=None if before is None else before.duration_s,
            lines=self._lines_of_started(run, before),
        )

    def _lines_of_started(self, run: RunInBook, before: PlanRun | None) -> tuple[PlanLine, ...]:
        """What it still holds. A plan never takes that away, and never adds to it."""
        held = [one for one in self._held[run.run_id] if _is_held(one)]

        if held:
            return tuple(
                PlanLine(
                    channel=one.line.channel or 1,
                    spool_id=one.line.spool_id,
                    slot=None,
                    takes_out_spool_id=None,
                    estimate_g=one.line.estimate_g,
                    reserved_g=one.line.reserved_g,
                    waste_missing=one.line.waste_missing,
                )
                for one in sorted(held, key=lambda one: one.line.channel or 1)
            )

        if before is None:
            return ()

        return tuple(replace(line, reserved_g=None) for line in before.lines)

    def _planned_run(self, planned: PlannedRun, place: int) -> PlanRun:
        run = self._question.book.runs[UUID(planned.run_id)]
        figures = self._question.figures[run.run_id]
        channels = {one.channel: one for one in figures.channels}
        replaced = {load.slot: load.replaces for load in planned.loads}
        lines: list[PlanLine] = []

        for channel in planned.channels:
            use = channel.uses[0] if channel.uses else None
            out = None if use is None or use.slot is None else replaced.get(use.slot)
            known = channels.get(channel.channel)
            lines.append(
                PlanLine(
                    channel=channel.channel,
                    spool_id=None if use is None else UUID(use.spool_id),
                    slot=None if use is None else use.slot,
                    takes_out_spool_id=None if out is None else UUID(out),
                    estimate_g=None if known is None else known.grams,
                    reserved_g=None if use is None else use.reserved_g,
                    waste_missing=figures.waste_missing,
                )
            )

        return replace(
            self._base(run),
            place=place,
            starts_at=planned.start_at,
            ends_at=planned.finish_at,
            # The first moment you can take it off.
            off_bed_at=planned.removal_start_at,
            is_placeholder=run.waits_for_slice,
            lines=tuple(sorted(lines, key=lambda line: line.channel)),
        )

    # --- Left out ------------------------------------------------------------------------------

    def _left_out_run(self, run: RunInBook, unplaced: Unplaced | None) -> PlanRun:
        base = replace(self._base(run), lines=self._lines_without_spool(run))

        if run.is_left_out:
            return replace(base, left_out=LeftOut(LeftOutBy.OWNER))

        waiting = self._question.left_out.get(run.run_id)

        if waiting is not None:
            return replace(base, left_out=waiting)

        return replace(base, left_out=self._why(run, unplaced))

    def _lines_without_spool(self, run: RunInBook) -> tuple[PlanLine, ...]:
        figures = self._question.figures.get(run.run_id)

        return tuple(
            PlanLine(
                channel=one.channel,
                spool_id=None,
                slot=None,
                takes_out_spool_id=None,
                estimate_g=one.grams,
                reserved_g=None,
                waste_missing=figures is not None and figures.waste_missing,
            )
            for one in (figures.channels if figures else ())
        )

    def _why(self, run: RunInBook, unplaced: Unplaced | None) -> LeftOut:
        """The first reason that applies, in the order of ``PlanLeftOutReason``."""
        figures = self._question.figures[run.run_id]

        if figures.estimate_id is None:
            return LeftOut(LeftOutBy.PLANNER, _why_no_figures(figures.state, run, self._question))

        if unplaced is None:
            return LeftOut(LeftOutBy.PLANNER, PlanLeftOutReason.NOT_FOUND)

        reason = unplaced.reason

        if reason is UnplacedReason.MISSING_ESTIMATE:
            return LeftOut(LeftOutBy.PLANNER, PlanLeftOutReason.NO_ESTIMATE)

        if reason is UnplacedReason.OLDER_VERSION:
            return LeftOut(LeftOutBy.PLANNER, PlanLeftOutReason.NEEDS_NEW_SLICE)

        if reason is UnplacedReason.UNKNOWN_FILAMENT:
            return LeftOut(LeftOutBy.PLANNER, PlanLeftOutReason.NO_SPOOL)

        if reason in (UnplacedReason.WAITS_FOR_UNPLACED, UnplacedReason.GATE_FAILED):
            # A fit check is named after its test, so both kinds are a planned print.
            waits_for = unplaced.waits_for[0] if unplaced.waits_for else None

            return LeftOut(
                LeftOutBy.PLANNER,
                PlanLeftOutReason.WAITS_FOR_PLATE,
                waits_for_run_id=None if waits_for is None else UUID(waits_for),
            )

        if reason is UnplacedReason.UNKNOWN_SPOOL_AMOUNT:
            named = [one for one in unplaced.missing if one.startswith("spool:")]
            spool_id = UUID(named[0].removeprefix("spool:")) if named else None

            return self._about_spool(run, PlanLeftOutReason.SPOOL_NOT_WEIGHED, spool_id)

        if reason is UnplacedReason.OPTIONAL_NO_TIME:
            return LeftOut(LeftOutBy.PLANNER, PlanLeftOutReason.DEADLINE)

        if reason is UnplacedReason.BLOCKED:
            return self._blocked(run, unplaced, self._blockers.get(unplaced.run_id))

        return LeftOut(LeftOutBy.PLANNER, PlanLeftOutReason.NOT_FOUND)

    def _blocked(self, run: RunInBook, unplaced: Unplaced, blocker: Blocker | None) -> LeftOut:
        if blocker is not None and blocker.kind is BlockerKind.NO_MATCHING_SPOOL:
            return self._about_spool(run, PlanLeftOutReason.NO_SPOOL, None)

        short = unplaced.short_beside_plan or unplaced.shortfalls

        if short:
            least = short[0]
            spool_id = UUID(least.spool_id)
            found = self._about_spool(run, PlanLeftOutReason.TOO_LITTLE_FILAMENT, spool_id)
            stock = self._question.stock.get(spool_id)

            return replace(
                found,
                short_g=least.short_g,
                at_least=stock is not None and stock.why_not_new is WhyNotNew.IN_USE,
            )

        if unplaced.in_use_spool_ids:
            spool_id = UUID(unplaced.in_use_spool_ids[0])

            return self._about_spool(run, PlanLeftOutReason.SPOOL_IN_USE, spool_id)

        if blocker is not None and blocker.kind in (
            BlockerKind.SPOOL_CAPACITY,
            BlockerKind.SPOOL_PIN,
        ):
            pinned = None if blocker.spool_id is None else UUID(blocker.spool_id)

            return self._about_spool(run, PlanLeftOutReason.TOO_LITTLE_FILAMENT, pinned)

        return LeftOut(LeftOutBy.PLANNER, PlanLeftOutReason.NOT_FOUND)

    def _about_spool(
        self, run: RunInBook, reason: PlanLeftOutReason, spool_id: UUID | None
    ) -> LeftOut:
        """Names the colour that belongs to the spool, with what it needs."""
        problem_run = next(one for one in self._question.problem.runs if one.id == str(run.run_id))
        needs = [need for need in problem_run.channels if need.reserve_g]
        need = needs[0] if needs else None

        if spool_id is not None:
            colour = self._colours.get(str(spool_id))
            need = next((one for one in needs if one.colour == colour), need)

        return LeftOut(
            LeftOutBy.PLANNER,
            reason,
            channel=None if need is None else need.channel,
            spool_id=spool_id,
            needed_g=None if need is None else need.reserve_g,
        )

    @property
    def _colours(self) -> Mapping[str, str | None]:
        return {spool.id: spool.colour for spool in self._question.problem.spools}


def _why_no_figures(
    state: EstimateState | None, run: RunInBook, question: PlanQuestion
) -> PlanLeftOutReason:
    if state is EstimateState.NOT_CONFIRMED:
        return PlanLeftOutReason.NOT_CONFIRMED

    if state in (EstimateState.OLD, EstimateState.COULDNT_COMPARE):
        is_older = question.figures[run.run_id].holds_older_version

        return PlanLeftOutReason.NEEDS_NEW_SLICE if is_older else PlanLeftOutReason.OLD_ESTIMATE

    # Without grams or a time as well: "Unknown", never 0.
    return PlanLeftOutReason.NO_ESTIMATE


def _is_held(one: Reservation) -> bool:
    return one.state in (ReservationState.HELD, ReservationState.AWAITING_SETTLEMENT)


# --- Totals ---------------------------------------------------------------------------------------


def _totals(question: PlanQuestion, result: PlanResult, runs: tuple[PlanRun, ...]) -> PlanTotals:
    planned = [run for run in runs if run.place is not None and not run.had_started]
    placed = [run for run in runs if run.place is not None]
    left_by_planner = [
        run for run in runs if run.left_out is not None and run.left_out.by is LeftOutBy.PLANNER
    ]
    # A print that failed isn't one of the plates to make: its second try is.
    failed = {run.run_id for run in question.book.started_runs if run.stage is Stage.NOT_GOOD}
    counted = [run for run in placed if run.run_id not in failed]
    reserved_g = sum(
        (line.reserved_g for run in placed for line in run.lines if line.reserved_g is not None),
        _ZERO,
    )
    totals = PlanTotals(
        plates_planned=len(counted),
        plates_total=len(counted) + len(left_by_planner),
        reserved_g=reserved_g,
        spool_loads=result.totals.spool_loads if result.has_clock_times else None,
    )
    has_all_times = all(run.starts_at and run.ends_at for run in planned)
    last = max(planned, key=lambda run: run.place or 0, default=None)

    if last is None or not has_all_times or last.ends_at is None:
        return totals

    ends = [run.ends_at for run in planned if run.ends_at is not None]
    durations = [run.duration_s or 0 for run in planned]
    swap_s = len(planned) * question.settings.swap_time_s
    begins, still_printing_s = _begin(question)
    last_end = max(ends)
    whole_s = int((last_end - begins).total_seconds())
    print_s = sum(durations) + still_printing_s

    return replace(
        totals,
        print_s=print_s,
        swap_s=swap_s,
        waiting_s=max(whole_s - print_s - swap_s, 0),
        visits=result.totals.visits,
        night_ends=_night_ends(question, ends),
        last_print_ends_at=last_end,
        off_bed_at=last.off_bed_at,
        fastest_ends_at=result.fastest_finish_at,
        fastest_visits=result.fastest_visits,
    )


def _begin(question: PlanQuestion) -> tuple[datetime, int]:
    """From when the time of the plan counts, and how long a plate of it still prints.

    A print outside the plan only keeps the printer busy: the plan begins at its end.
    """
    last = question.bed.last

    if last is None or last.ends_at is None:
        return question.now, 0

    if last.planned_run_id in question.book.runs:
        return question.now, int((last.ends_at - question.now).total_seconds())

    return last.ends_at, 0


def _night_ends(question: PlanQuestion, ends: list[datetime]) -> int:
    first_day = question.now.date() - timedelta(days=1)
    day_count = (max(ends).date() - first_day).days + 2
    calendar = Calendar(question.problem.hours, first_day, day_count)

    return sum(calendar.sleep_at(to_seconds(end)) is not None for end in ends)


# --- The same as the accepted plan ----------------------------------------------------------------


def is_same_plan(question: PlanQuestion, new: NewPlan) -> bool:
    """The same prints in the same order, on the same spools, for the same grams. Times alone are
    no difference: those follow what really happens."""
    accepted = question.accepted

    # The times of a plan from another source are of another clock, so the owner needs the new one.
    if accepted is None or is_on_other_clock(accepted, question.source.kind):
        return False

    # Something was added since. When it can't be planned, the owner has to hear why.
    known = {run.run_id for run in accepted.runs}

    if any(run.run_id not in known for run in new.runs if not run.had_started):
        return False

    over = {run.run_id for run in new.runs if run.had_started} | question.over

    return _what_is_planned(new, over) == _what_is_planned(accepted, over)


def _what_is_planned(plan: NewPlan, over: set[UUID]) -> list[tuple[object, ...]]:
    return [
        (
            run.run_id,
            run.is_placeholder,
            tuple((line.channel, line.spool_id, line.reserved_g) for line in run.lines),
        )
        for run in sorted(plan.runs, key=lambda run: run.place or 0)
        if run.place is not None and run.run_id not in over
    ]
