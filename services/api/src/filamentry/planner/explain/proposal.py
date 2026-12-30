"""A proposal as its page shows it."""

from collections import defaultdict
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.errors import NotFoundError
from filamentry.imports import service as imports
from filamentry.planner import plan_store
from filamentry.planner.builds import pieces
from filamentry.planner.explain.names import PlanNames
from filamentry.planner.explain.plan_views import PlanReader, moves_of
from filamentry.planner.explain.sentences import (
    cause_line,
    compared_headline,
    end_headline,
    left_out_text,
    title_of,
    why_plates_move,
)
from filamentry.planner.explain.two_sources import (
    TIMES_NOT_COMPARED,
    SlotsShown,
    moves_without_times,
)
from filamentry.planner.follow.plan_clock import (
    PlanClock,
    are_on_two_clocks,
    clock_of_plan,
    clock_of_source,
    is_on_other_clock,
)
from filamentry.planner.plan_contracts import (
    CauseCode,
    ChangedInput,
    LeftOutBy,
    PlanLeftOutReason,
    PlanRun,
    PlanState,
    StoredPlan,
)
from filamentry.planner.plan_models import CalculationRow
from filamentry.planner.problem.basis import changed_since
from filamentry.planner.problem.build import planner_now
from filamentry.planner.schemas_calculate import (
    NoUsableSpool,
    PlateShortageView,
    ProposalLayout,
    ProposalNote,
    ProposalProjectView,
    ProposalView,
    SmallestChangeView,
)
from filamentry.planner.schemas_plan import CauseView, MoveView, NightSwitchesView, TotalsView
from filamentry.printer import service as printer
from filamentry.spools.contracts import SpoolStock

# These can still be accepted, as long as nothing changed (D5, "The address of an old proposal").
_ACCEPTABLE = (PlanState.PROPOSAL, PlanState.TURNED_DOWN)
_NO_SPOOL_REASONS = (
    PlanLeftOutReason.NO_SPOOL,
    PlanLeftOutReason.SPOOL_NOT_WEIGHED,
    PlanLeftOutReason.SPOOL_IN_USE,
)
# The page of these is about one plate that can't be planned.
_ABOUT_ONE_PLATE = (
    ProposalLayout.SPOOL_TOO_SMALL,
    ProposalLayout.NO_USABLE_SPOOL,
    ProposalLayout.DOES_NOT_FIT,
)


def read_proposal(session: Session, plan_id: UUID) -> ProposalView:
    """Also one that was turned down or replaced. ``not_found`` when it never existed."""
    plan = plan_store.read_plan(session, plan_id)

    if plan is None:
        raise NotFoundError("This proposal does not exist.")

    before = (
        None
        if plan.previous_plan_id is None
        else plan_store.read_plan(session, plan.previous_plan_id)
    )

    return _Proposal(session, plan, before).view()


class _Proposal:
    def __init__(self, session: Session, plan: StoredPlan, before: StoredPlan | None) -> None:
        self._session = session
        self._plan = plan
        self._before = before
        self._names = PlanNames(session, plan, before)
        self._now = planner_now(session)
        self._planned = [run for run in plan.runs if run.place is not None and not run.had_started]
        self._left_out = [
            run
            for run in plan.runs
            if run.left_out is not None and run.left_out.by is LeftOutBy.PLANNER
        ]
        self._result = self._calculated()
        self._has_two_clocks = before is not None and are_on_two_clocks(before, plan)
        self._source = printer.source_state(session).kind
        self._refused = self._spools_no_slot_takes()
        self._about = self._what_it_is_about()

    def _calculated(self) -> dict[str, Any]:
        """What was worked out beside the plan, such as the smallest changes."""
        if self._plan.calculation_id is None:
            return {}

        row = self._session.get(CalculationRow, self._plan.calculation_id)

        return {} if row is None else row.result or {}

    def view(self) -> ProposalView:
        plan = self._plan
        before = self._before
        reader = PlanReader(self._session, plan, names=self._names)
        old = None if before is None else PlanReader(self._session, before, names=self._names)
        layout = self._layout()
        changed = self._changed()
        accepted = plan_store.accepted_plan(self._session)
        accepted_id = None if accepted is None else accepted.plan_id
        # Only then the page has something else to compare with.
        accepted_elsewhere = plan.state in _ACCEPTABLE and accepted_id != plan.previous_plan_id
        newest = plan_store.open_proposal(self._session)
        slots = SlotsShown(self._refused)
        about = self._about
        late_s = self._result.get("late_s")

        return ProposalView(
            plan_id=plan.plan_id,
            state=plan.state,
            newest_plan_id=None if newest is None else newest.plan_id,
            layout=layout,
            title=title_of(plan.causes),
            cause=cause_line(plan.causes),
            causes=[CauseView(code=one.code, facts=one.facts) for one in plan.causes],
            headline=self._headline(layout),
            why=self._why(),
            made_at=plan.made_at,
            basis=plan.basis.fingerprint,
            changed=list(changed),
            accepted_elsewhere=accepted_elsewhere,
            can_accept=(
                plan.state in _ACCEPTABLE
                and not changed
                and not accepted_elsewhere
                and bool(self._planned)
                and self._adds_work_or_replans(layout)
            ),
            has_accepted_plan=accepted is not None,
            is_proven=plan.is_proven,
            is_demo=plan.is_demo,
            totals=self._totals(),
            totals_before=None if before is None else TotalsView.model_validate(before.totals),
            ends_later_s=self._ends_later_s(),
            late_s=late_s or None,
            rows=slots.rows(reader.rows()),
            days=reader.days(),
            visits=slots.visits(reader.visits()),
            rows_before=[] if old is None else old.rows(),
            days_before=[] if old is None else old.days(),
            moves=self._moves(),
            projects=self._projects(),
            notes=self._notes(),
            about=None if about is None else self._names.plate(about),
            about_left_out=(
                None
                if about is None or about.left_out is None
                else reader.left_out(about, about.left_out)
            ),
            no_usable_spool=(
                self._no_usable_spool() if layout is ProposalLayout.NO_USABLE_SPOOL else None
            ),
            shortages=self._shortages(),
            smallest_changes=[
                SmallestChangeView.model_validate(one) for one in self._result.get("changes", [])
            ],
            night_switches=(
                None
                if plan.night_switches is None
                else NightSwitchesView.model_validate(plan.night_switches)
            ),
            printed_before=pieces.printed_before(
                self._session,
                sorted({run.project_id for run in plan.runs if run.project_id is not None}),
            ),
        )

    # --- Which page ----------------------------------------------------------------------------

    def _adds_work_or_replans(self, layout: ProposalLayout) -> bool:
        """A blocked addition alone must not replace the schedule already in use.

        A mixed addition can still commit the new plates that fit.
        """
        if self._before is None or layout not in _ABOUT_ONE_PLATE:
            return True

        scheduled = {run.run_id for run in self._before.runs if run.place is not None}
        return any(run.run_id not in scheduled for run in self._planned)

    def _what_it_is_about(self) -> PlanRun | None:
        """The plate that the proposal is about and that can't be planned, or the first one when
        nothing can be planned."""
        plate_id = self._plan.about_plate_id
        project_id = self._plan.about_project_id

        if plate_id is not None:
            of_plate = [run for run in self._left_out if run.plate_id == plate_id]

            if of_plate:
                return of_plate[0]

        elif project_id is not None:
            of_project = [run for run in self._left_out if run.project_id == project_id]
            has_a_place = any(run.project_id == project_id for run in self._planned)

            if of_project and not has_a_place:
                return of_project[0]

        return self._left_out[0] if self._left_out and not self._planned else None

    def _layout(self) -> ProposalLayout:
        """The first that applies (D5, "Which layout a proposal has")."""
        # A first plan stays one as long as at least one plate can be planned.
        if self._before is None and self._planned:
            return ProposalLayout.FIRST_PLAN

        if self._about is not None and self._about.left_out is not None:
            if self._is_bigger_than_every_spool(self._about):
                return ProposalLayout.SPOOL_TOO_SMALL

            if self._about.left_out.reason in _NO_SPOOL_REASONS:
                return ProposalLayout.NO_USABLE_SPOOL

            return ProposalLayout.DOES_NOT_FIT

        codes = {cause.code for cause in self._plan.causes}

        if codes & {CauseCode.PRINT_FAILED, CauseCode.DID_NOT_FIT, CauseCode.NEW_REVISION}:
            return ProposalLayout.AFTER_FAILURE

        if CauseCode.MODEL_ADDED in codes:
            return ProposalLayout.PROJECT_ADDED

        return ProposalLayout.COMPARE if self._before is not None else ProposalLayout.FIRST_PLAN

    def _spools_for(self, run: PlanRun) -> list[SpoolStock]:
        """Of the material and colour that is short, and of the kind that the plate may use."""
        plate = self._names.plates.get(run.plate_id)
        channel = None if run.left_out is None else run.left_out.channel
        own = next(
            (one for one in (() if plate is None else plate.channels) if one.channel == channel),
            None,
        )

        if own is None or own.material is None:
            return []

        colour = imports.colour_name(own.colour_name, own.colour_hex)

        return [
            stock
            for stock in self._names.stock.values()
            if not stock.retired
            and stock.material is not None
            and stock.material.casefold() == own.material.casefold()
            and _same(colour, imports.colour_name(stock.colour_name, stock.colour_hex))
        ]

    def _is_bigger_than_every_spool(self, run: PlanRun) -> bool:
        left_out = run.left_out

        if left_out is None or left_out.reason is not PlanLeftOutReason.TOO_LITTLE_FILAMENT:
            return False

        amounts = [stock.net_g for stock in self._spools_for(run) if stock.simulated == run.is_demo]
        needed_g = left_out.needed_g

        return (
            needed_g is not None
            and bool(amounts)
            and all(amount is not None and amount < needed_g for amount in amounts)
        )

    def _no_usable_spool(self) -> NoUsableSpool | None:
        about = self._about

        if about is None or about.left_out is None:
            return None

        if about.left_out.reason is PlanLeftOutReason.SPOOL_NOT_WEIGHED:
            return NoUsableSpool.NOT_WEIGHED

        if about.left_out.reason is PlanLeftOutReason.SPOOL_IN_USE:
            return NoUsableSpool.IN_USE

        same_kind = [
            stock
            for stock in self._names.stock.values()
            if stock.simulated == about.is_demo and not stock.retired
        ]
        others = [stock for stock in self._spools_for(about) if stock.simulated != about.is_demo]

        if others and not about.is_demo:
            return NoUsableSpool.ONLY_SAMPLE_SPOOLS

        return NoUsableSpool.NO_SPOOL_OF_COLOUR if same_kind else NoUsableSpool.NO_SPOOLS

    # --- What it says --------------------------------------------------------------------------

    def _changed(self) -> tuple[ChangedInput, ...]:
        if self._plan.state not in _ACCEPTABLE:
            return ()

        changed = changed_since(self._session, self._plan)

        # Its slots and times are those of the source it was made with.
        if not changed and is_on_other_clock(self._plan, self._source):
            return (ChangedInput.SLOT,)

        return changed

    def _why(self) -> list[str]:
        if self._before is None:
            return []

        if self._has_two_clocks:
            return [TIMES_NOT_COMPARED]

        return why_plates_move(self._names, self._before, self._plan)

    def _moves(self) -> list[MoveView]:
        if self._before is None:
            return []

        moves = moves_of(self._names, self._before, self._plan)

        return moves_without_times(moves) if self._has_two_clocks else moves

    def _spools_no_slot_takes(self) -> frozenset[UUID]:
        """The slots of the recorded demo take sample spools only, and your own printer yours."""
        clock = clock_of_plan(self._plan) or clock_of_source(self._source)
        takes_samples = clock is PlanClock.RECORDING

        return frozenset(
            line.spool_id
            for run in self._plan.runs
            for line in run.lines
            if line.spool_id is not None
            and (stock := self._names.stock.get(line.spool_id)) is not None
            and stock.simulated != takes_samples
        )

    def _totals(self) -> TotalsView:
        totals = TotalsView.model_validate(self._plan.totals)

        # Nobody can count what to load where a spool can't go.
        return totals.model_copy(update={"spool_loads": None}) if self._refused else totals

    def _headline(self, layout: ProposalLayout) -> str:
        about = self._about

        if layout in _ABOUT_ONE_PLATE and about is not None and about.left_out is not None:
            return left_out_text(self._names, about, about.left_out)

        if self._before is None or self._has_two_clocks:
            return end_headline(self._plan.totals, self._now)

        return compared_headline(self._before.totals, self._plan.totals)

    def _ends_later_s(self) -> int | None:
        off_bed_at = self._plan.totals.off_bed_at
        before_at = None if self._before is None else self._before.totals.off_bed_at

        if off_bed_at is None or before_at is None or self._has_two_clocks:
            return None

        return int((off_bed_at - before_at).total_seconds())

    def _notes(self) -> list[ProposalNote]:
        totals = self._plan.totals
        reasons = [run.left_out for run in self._left_out if run.left_out is not None]
        saves_a_visit = (
            totals.visits is not None
            and totals.fastest_visits is not None
            and totals.visits < totals.fastest_visits
        )
        is_in_use = any(
            one.reason is PlanLeftOutReason.SPOOL_IN_USE or one.at_least for one in reasons
        )
        waste_missing = any(line.waste_missing for run in self._planned for line in run.lines)
        notes = {
            ProposalNote.SAVES_A_VISIT: saves_a_visit,
            ProposalNote.PARTLY_PLANNED: bool(self._planned) and bool(self._left_out),
            ProposalNote.SPOOLS_IN_USE: self._before is None and is_in_use,
            ProposalNote.WASTE_MISSING: waste_missing,
            ProposalNote.NOT_PROVEN: not self._plan.is_proven,
            ProposalNote.FIGURES_NOT_CONFIRMED: any(
                one.reason is PlanLeftOutReason.NOT_CONFIRMED for one in reasons
            ),
            ProposalNote.LATE: bool(self._result.get("late_s")),
        }

        return [note for note, applies in notes.items() if applies]

    def _shortages(self) -> list[PlateShortageView]:
        """Per spool that falls short: every plate on it, and the one that doesn't fit."""
        short: defaultdict[UUID, list[PlanRun]] = defaultdict(list)

        for run in self._left_out:
            left_out = run.left_out

            if left_out is not None and left_out.spool_id is not None and left_out.short_g:
                short[left_out.spool_id].append(run)

        return [self._shortage(spool_id, runs) for spool_id, runs in short.items()]

    def _shortage(self, spool_id: UUID, runs: Sequence[PlanRun]) -> PlateShortageView:
        first = runs[0].left_out
        spool = self._names.spool(spool_id)
        assert first is not None and first.needed_g is not None  # noqa: S101 - it is short
        assert spool is not None  # noqa: S101 - the names were read for these plans
        on_spool = [
            run
            for run in self._plan.runs
            if run.place is not None
            and any(line.spool_id == spool_id and line.reserved_g for line in run.lines)
        ]
        held_g = sum(
            line.reserved_g
            for run in on_spool
            for line in run.lines
            if line.spool_id == spool_id and line.reserved_g is not None
        )
        needed_g = held_g + first.needed_g

        return PlateShortageView(
            spool=spool,
            available_g=None if first.short_g is None else needed_g - first.short_g,
            needed_g=needed_g,
            short_g=first.short_g,
            at_least=first.at_least,
            plates=[self._names.plate(run) for run in (*on_spool, runs[0])],
        )

    def _projects(self) -> list[ProposalProjectView]:
        """Next print first. Empty with one project: the page then says everything about it."""
        by_project: defaultdict[UUID, list[PlanRun]] = defaultdict(list)

        for run in self._plan.runs:
            by_owner = run.left_out is not None and run.left_out.by is LeftOutBy.OWNER

            if run.project_id is not None and not by_owner:
                by_project[run.project_id].append(run)

        if len(by_project) < 2:
            return []

        views = [self._project(project_id, runs) for project_id, runs in by_project.items()]

        return sorted(
            views,
            key=lambda one: (
                one.next_start_at is None,
                0.0 if one.next_start_at is None else one.next_start_at.timestamp(),
                str(one.project_id),
            ),
        )

    def _project(self, project_id: UUID, runs: Sequence[PlanRun]) -> ProposalProjectView:
        placed = [run for run in runs if run.place is not None]
        coming = [run for run in placed if not run.had_started]
        starts = [run.starts_at for run in coming if run.starts_at is not None]
        ends = [run.ends_at for run in placed if run.ends_at is not None]
        tentative_from = min(
            (run.place or 0 for run in self._plan.runs if run.is_placeholder and run.place),
            default=None,
        )
        last_place = max((run.place or 0 for run in placed), default=0)

        return ProposalProjectView(
            project_id=project_id,
            name=self._names.projects.get(project_id),
            plates_planned=len(placed),
            plates_total=len(runs),
            next_start_at=min(starts, default=None),
            last_print_ends_at=max(ends) if ends and len(ends) == len(placed) else None,
            end_is_tentative=tentative_from is not None and last_place >= tentative_from,
            is_first=project_id == self._plan.first_project_id,
        )


def _same(one: str | None, other: str | None) -> bool:
    return one is not None and other is not None and one.casefold() == other.casefold()
