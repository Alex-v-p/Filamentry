"""The rows of "Plates in order", with real times for what has started."""

from dataclasses import replace
from functools import cached_property
from uuid import UUID

from filamentry.imports.contracts import ChannelRequirement
from filamentry.planner.follow.facts import OpenPrint, PlanNow, StartedRun
from filamentry.planner.follow.filament import PlanFilament, Shortage, has_unknown_grams
from filamentry.planner.follow.names import Names
from filamentry.planner.follow.row_status import (
    FiguresOfRow,
    PrintOfRow,
    RowFacts,
    row_status,
)
from filamentry.planner.follow.slots import SlotSteps
from filamentry.planner.plan_contracts import (
    DraftKind,
    Forecast,
    ForecastRun,
    LeftOut,
    LeftOutBy,
    PlanLeftOutReason,
    PlanLine,
    PlanRun,
    RowStatus,
    draft_field,
)
from filamentry.planner.schemas_follow import AcceptedRowView, RowShortageView
from filamentry.planner.schemas_plan import (
    LeftOutView,
    PlannedLineView,
    TimesView,
)
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    AttemptSummary,
    OwnerResult,
    SourceKind,
)
from filamentry.spools import service as spools
from filamentry.spools.contracts import OWN_SLOTS, SlotKind

_NO_TIMES = TimesView(
    starts_at=None, ends_at=None, off_bed_at=None, start_is_tentative=False, end_is_tentative=False
)


class PlanRows:
    def __init__(
        self, now: PlanNow, forecast: Forecast, names: Names, filament: PlanFilament
    ) -> None:
        self.now = now
        self.names = names
        self.filament = filament
        self._forecast = {one.run_id: one for one in forecast.runs}
        self._runs = {run.run_id: run for run in now.plan.runs}
        self._started = {one.run.run_id: one for one in now.started}
        coming = [
            self._runs[one.run_id] for one in forecast.runs if one.run_id not in self._started
        ]
        self.slots = SlotSteps(now, coming)

    @cached_property
    def all(self) -> list[AcceptedRowView]:
        """In the order of the plan, and what is left out after it."""
        placed = [self._row(self._runs[run_id]) for run_id in self._forecast]
        left_out = [
            self._row(run)
            for run in self.now.plan.runs
            if run.run_id not in self._forecast and run.left_out is not None
        ]

        return [*placed, *left_out]

    @cached_property
    def by_run(self) -> dict[UUID, AcceptedRowView]:
        return {row.plate.run_id: row for row in self.all}

    def _row(self, run: PlanRun) -> AcceptedRowView:
        started = self._started.get(run.run_id)
        times = self._forecast.get(run.run_id)
        plate = self.now.plates.get(run.plate_id)
        settings = self.now.plate_row(run)
        counted = None if started is None else pieces_of(started.attempt)
        open_print = None if started is None else started.open_print

        status = self._status(run, started)

        return AcceptedRowView(
            plate=self.names.plate(run.run_id),
            place=None if times is None else times.place,
            status=status,
            progress_pct=(
                open_print.progress_pct
                if open_print is not None and not open_print.has_ended
                else None
            ),
            good_pieces=None if counted is None else counted[0],
            pieces=None if counted is None else counted[1],
            lines=self.lines(run),
            duration_s=run.duration_s,
            times=_times(times),
            left_out=None if started is not None else self._left_out(run),
            waste_missing=any(line.waste_missing for line in run.lines),
            shape_not_checked=plate is not None and plate.shape_not_checked,
            is_placeholder=run.is_placeholder,
            is_pinned=self._is_pinned(run),
            is_optional=settings is not None and settings.is_optional,
            overnight="as_rules" if settings is None else settings.overnight,
            waits_for_fit_of=(
                None if times is None else self.names.plate_if_planned(times.waits_for_fit_of)
            ),
            attempt_id=None if started is None else started.attempt.attempt_id,
            is_in_accepted_plan=run.place is not None,
            has_started=started is not None,
            short=(
                self._short(run)
                if status is RowStatus.TOO_LITTLE_FILAMENT and times is not None
                else None
            ),
        )

    @cached_property
    def _shortages(self) -> dict[UUID, Shortage]:
        """By plate. With two short spools the first one is named."""
        found: dict[UUID, Shortage] = {}

        for one in self.filament.shortages():
            for run_id in one.run_ids:
                found.setdefault(run_id, one)

        return found

    def _short(self, run: PlanRun) -> RowShortageView | None:
        one = self._shortages.get(run.run_id)

        if one is None:
            return None

        return RowShortageView(
            spool=self.names.spool(one.spool_id), short_g=one.short_g, at_least=one.at_least
        )

    def _is_pinned(self, run: PlanRun) -> bool:
        pin = self.now.plan.draft.get(draft_field(DraftKind.PIN, run.run_id))

        # A pin without a place was taken away.
        return pin is not None and pin["place"] is not None

    # --- Status ---

    def _status(self, run: PlanRun, started: StartedRun | None) -> RowStatus:
        plate = self.now.plates.get(run.plate_id)
        times = self._forecast.get(run.run_id)

        return row_status(
            RowFacts(
                print=None if started is None else print_of_row(started),
                left_out=self._left_out_now(run),
                figures=(
                    FiguresOfRow(run.estimate_state)
                    if plate is None or self.now.has_the_figures_of_the_plan(run)
                    else FiguresOfRow(
                        None if plate.state is None else plate.state.state,
                        plate.holds_older_version and not self.now.may_print_older(run),
                    )
                ),
                waits_for_slice=self.now.waits_for_slice(run),
                waits_for_fit=times is not None and times.waits_for_fit_of is not None,
                is_short=run.run_id in self._shortages,
            )
        )

    # --- Spools ---

    def lines(self, run: PlanRun) -> list[PlannedLineView]:
        started = self._started.get(run.run_id)
        hand_slots = (
            self._slots_when_started(started)
            if started is not None and started.attempt.origin is AttemptOrigin.MANUAL
            else None
        )

        return [self._line(run, line, hand_slots) for line in run.lines]

    def _line(
        self, run: PlanRun, line: PlanLine, hand_slots: dict[UUID, int] | None
    ) -> PlannedLineView:
        channel = self._channel(run, line.channel)
        step = self.slots.of(run.run_id, line.channel)
        plate = self.now.plates.get(run.plate_id)
        started = self._started.get(run.run_id)
        held_g = self.filament.held_g(run.run_id, line)

        slot = line.slot if step is None else step.slot

        if hand_slots is not None:
            slot = None if line.spool_id is None else hand_slots.get(line.spool_id)

        return PlannedLineView(
            channel=line.channel,
            material=None if channel is None else channel.material,
            colour_name=None if channel is None else channel.colour_name,
            colour_hex=None if channel is None else channel.colour_hex,
            spool=None if line.spool_id is None else self.names.spool(line.spool_id),
            slot=slot,
            takes_out=(
                None if step is None or step.takes_out is None else self.names.spool(step.takes_out)
            ),
            slot_is_loaded=step is not None and step.is_loaded,
            slot_is_unknown=step is not None and step.is_unknown,
            estimate_g=line.estimate_g,
            reserved_g=held_g,
            needed_g=line.reserved_g,
            estimate_state=(
                run.estimate_state
                if plate is None or plate.state is None or plate.estimate_id != run.estimate_id
                else plate.state.state
            ),
            grams_unknown=(
                held_g is not None
                and started is not None
                and started.open_print is not None
                and has_unknown_grams(started.open_print)
            ),
        )

    def _slots_when_started(self, started: StartedRun) -> dict[UUID, int]:
        """Recorded feeder slots of the spools this hand-logged print used."""
        at = started.attempt.started_at

        if at is None:
            return {}

        used = set(started.attempt.used_spool_ids)

        if started.open_print is not None:
            used.update(
                spool.spool_id
                for filament in started.open_print.print.filaments
                for spool in filament.spools
                if spool.is_certain
            )

        slots = self.now.source
        if not used or (started.attempt.simulated and slots.kind is not SourceKind.DEMO):
            return {}

        slots_id = slots.slots_id if started.attempt.simulated else OWN_SLOTS
        return {
            one.spool_id: one.channel
            for one in spools.slots_at(self.now.session, slots_id, at)
            if one.slot_kind is SlotKind.FEEDER
            and one.channel is not None
            and one.spool_id is not None
            and one.spool_id in used
        }

    def _channel(self, run: PlanRun, number: int | None) -> ChannelRequirement | None:
        plate = self.now.plates.get(run.plate_id)
        channels = () if plate is None else plate.channels

        return next((one for one in channels if one.channel == number), None)

    # --- Left out ---

    def _left_out_now(self, run: PlanRun) -> LeftOut | None:
        """With "Keep it left out" it is the owner who leaves it out, whatever the plan said."""
        row = self.now.rows.get(run.run_id)

        if run.place is None and row is not None and row.is_left_out:
            return LeftOut(LeftOutBy.OWNER)

        return run.left_out

    def _left_out(self, run: PlanRun) -> LeftOutView | None:
        left_out = self._left_out_now(run)

        if left_out is None:
            return None

        now_short = self._shortage_now(run, left_out)
        channel = self._channel(run, left_out.channel)
        used_by = None if left_out.spool_id is None else self.filament.used_by(left_out.spool_id)

        return LeftOutView(
            by=left_out.by,
            reason=left_out.reason,
            channel=left_out.channel,
            material=None if channel is None else channel.material,
            colour_name=None if channel is None else channel.colour_name,
            spool=None if left_out.spool_id is None else self.names.spool(left_out.spool_id),
            needed_g=left_out.needed_g,
            short_g=now_short.short_g,
            at_least=now_short.at_least,
            waits_for=self.names.plate_if_planned(left_out.waits_for_run_id),
            in_use_by=None if used_by is None else name_of_print(used_by),
        )

    def _shortage_now(self, run: PlanRun, left_out: LeftOut) -> LeftOut:
        """Every shortage is worked out for now: plates that were printed don't count any more."""
        if left_out.reason is not PlanLeftOutReason.TOO_LITTLE_FILAMENT:
            return left_out

        return replace(
            left_out,
            short_g=self.filament.shortage_of_left_out(run),
            at_least=(
                left_out.spool_id is not None
                and self.filament.used_by(left_out.spool_id) is not None
            ),
        )


def print_of_row(one: StartedRun) -> PrintOfRow:
    counted = pieces_of(one.attempt)

    return PrintOfRow(
        has_ended=one.has_ended,
        is_confirmed=is_confirmed(one.attempt),
        outcome=one.attempt.state,
        good_pieces=None if counted is None else counted[0],
        pieces=None if counted is None else counted[1],
    )


def is_confirmed(attempt: AttemptSummary) -> bool:
    """The owner said how it went. "Don't know yet" is no answer."""
    return (
        attempt.owner_result not in (None, OwnerResult.UNKNOWN)
        and attempt.usage_confirmed
        and attempt.state
        not in (
            AttemptState.RUNNING,
            AttemptState.ENDED_UNKNOWN,
        )
    )


def pieces_of(attempt: AttemptSummary) -> tuple[int, int] | None:
    """Good ones, and all on the plate. None: nobody knows, which is never 0."""
    if not attempt.contents_known or not attempt.contents:
        return None

    good = [one.good for one in attempt.contents]

    if any(one is None for one in good):
        return None

    return sum(one or 0 for one in good), sum(one.copies for one in attempt.contents)


def name_of_print(one: OpenPrint) -> str:
    return one.print.name or "A print"


def _times(one: ForecastRun | None) -> TimesView:
    if one is None:
        return _NO_TIMES

    return TimesView(
        starts_at=one.starts_at,
        ends_at=one.ends_at,
        off_bed_at=one.off_bed_at,
        start_is_tentative=one.starts_tentative,
        end_is_tentative=one.ends_tentative,
    )
