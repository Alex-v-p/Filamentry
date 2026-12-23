"""Turns a draft into the answer: instants, grams, visits, totals and what is left on each spool."""

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal

from filamentry.planner.engine.calendar import to_instant
from filamentry.planner.engine.drafts import Draft, Undated, estimates_of, last_finish
from filamentry.planner.engine.material import Portion, to_grams, to_mg_up
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.types import (
    PlannedChannel,
    PlannedRun,
    PlanTotals,
    Removal,
    SlotLoad,
    SpoolOutcome,
    SpoolUse,
    Visit,
)

_NOTHING = Draft(())


class Assembler:
    def __init__(self, prepared: Prepared, draft: Draft | None) -> None:
        self._prepared = prepared
        self._draft = draft or _NOTHING
        # A running print without a known end: the order holds, the times mean nothing.
        self.has_clock_times = all(run.finish_at is not None for run in prepared.problem.active)
        # Totals about time cover the whole plan, so one run without times makes them unknown.
        self.has_all_times = self.has_clock_times and not self._draft.undated
        self._reserved = [0] * len(prepared.spools)
        self._expected = [0] * len(prepared.spools)
        self.planned = self._planned_runs()

    def removals(self) -> tuple[Removal, ...]:
        if not self.has_clock_times:
            return ()

        return tuple(
            Removal(
                takeoff.run_id,
                takeoff.printer_id,
                to_instant(takeoff.block.begin),
                to_instant(takeoff.block.end),
            )
            for takeoff in self._draft.takeoffs
        )

    def spools(self) -> tuple[SpoolOutcome, ...]:
        outcomes: list[SpoolOutcome] = []

        for index, spool in enumerate(self._prepared.spools):
            available = spool.available_g or Decimal(0)
            reserved = to_grams(self._reserved[index])
            expected = to_grams(self._expected[index])
            outcomes.append(
                SpoolOutcome(
                    spool.id, available, reserved, available - reserved, available - expected
                )
            )

        return tuple(outcomes)

    def visits(self) -> tuple[Visit, ...]:
        if not self.has_clock_times:
            return ()

        actions: dict[int, list[_Action]] = {}

        for action in self._actions():
            window = self._prepared.calendar.window_at(action.end)

            if window is not None:
                actions.setdefault(window, []).append(action)

        return tuple(self._visit(window, actions[window]) for window in sorted(actions))

    def totals(self) -> PlanTotals:
        placements = self._draft.placements
        allowances = self._prepared.problem.allowances
        loads = sum(len(placement.loads) for placement in placements)
        durations = [placement.finish - placement.start for placement in placements]
        durations_of_undated = [
            self._prepared.runs[item.run_id].duration_s for item in self._draft.undated
        ]
        known = [*durations, *(length for length in durations_of_undated if length is not None)]
        print_s = None if None in durations_of_undated else sum(known)
        reserved = to_grams(sum(self._reserved))
        takeoffs = self._draft.takeoffs

        if not self.has_all_times:
            return PlanTotals(print_s, None, None, reserved, loads, None, None, None)

        swaps = (len(placements) + len(takeoffs)) * allowances.handling_s
        swaps += sum(placement.swap for placement in placements)
        ends = [placement.removal.end for placement in placements]
        ends += [takeoff.block.end for takeoff in takeoffs]
        is_empty = not placements and not takeoffs

        return PlanTotals(
            print_s=print_s,
            handling_s=swaps + loads * allowances.loading_s,
            waiting_s=self._waiting(),
            reserved_g=reserved,
            spool_loads=loads,
            visits=len(self.visits()),
            last_print_finish_at=(
                None if is_empty else to_instant(last_finish(self._prepared, self._draft))
            ),
            project_complete_at=None if is_empty else to_instant(max(ends)),
        )

    # --- Runs ------------------------------------------------------------------------------------

    def _planned_runs(self) -> tuple[PlannedRun, ...]:
        positions: dict[str, int] = {}
        planned: list[PlannedRun] = []

        for placement in self._draft.placements:
            positions[placement.printer_id] = positions.get(placement.printer_id, 0) + 1
            planned.append(
                PlannedRun(
                    run_id=placement.run_id,
                    printer_id=placement.printer_id,
                    position=positions[placement.printer_id],
                    channels=self._channels(
                        placement.run_id, placement.portions, dict(placement.slots)
                    ),
                    loads=placement.loads,
                    loading_start_at=self._instant(placement.loading_start),
                    start_at=self._instant(placement.start),
                    finish_at=self._instant(placement.finish),
                    removal_start_at=self._instant(placement.removal.begin),
                    removal_end_at=self._instant(placement.removal.end),
                    tentative_gate_ids=self._prepared.tentative_gates(placement.run_id),
                    swap_start_at=(
                        self._instant(placement.loading_start - placement.swap)
                        if placement.swap
                        else None
                    ),
                )
            )

        for item in self._draft.undated:
            positions[item.printer_id] = positions.get(item.printer_id, 0) + 1
            planned.append(self._without_times(item, positions[item.printer_id]))

        return tuple(planned)

    def _without_times(self, item: Undated, position: int) -> PlannedRun:
        return PlannedRun(
            run_id=item.run_id,
            printer_id=item.printer_id,
            position=position,
            channels=self._channels(item.run_id, item.portions, {}),
            loads=(),
            loading_start_at=None,
            start_at=None,
            finish_at=None,
            removal_start_at=None,
            removal_end_at=None,
            tentative_gate_ids=self._prepared.tentative_gates(item.run_id),
        )

    def _channels(
        self,
        run_id: str,
        lines: Iterable[tuple[int, tuple[Portion, ...]]],
        slots: dict[int, int],
    ) -> tuple[PlannedChannel, ...]:
        run = self._prepared.runs[run_id]
        estimates = {need.channel: to_mg_up(need.grams or Decimal(0)) for need in run.channels}
        channels: list[PlannedChannel] = []

        for channel, portions in lines:
            uses: list[SpoolUse] = []

            for portion, share in zip(
                portions, estimates_of(portions, estimates[channel]), strict=True
            ):
                spool = self._prepared.spools[portion.spool]
                self._reserved[portion.spool] += portion.reserve_mg
                self._expected[portion.spool] += share
                available = spool.available_g or Decimal(0)

                uses.append(
                    SpoolUse(
                        spool_id=spool.id,
                        slot=slots.get(portion.spool),
                        reserved_g=to_grams(portion.reserve_mg),
                        estimate_g=to_grams(share),
                        expected_leftover_g=available - to_grams(self._expected[portion.spool]),
                    )
                )

            channels.append(PlannedChannel(channel, tuple(uses)))

        return tuple(sorted(channels, key=lambda item: item.channel))

    def _instant(self, seconds: int) -> datetime | None:
        return to_instant(seconds) if self.has_clock_times else None

    # --- Visits and waiting ----------------------------------------------------------------------

    def _actions(self) -> list[_Action]:
        actions = [
            _Action(takeoff.block.begin, takeoff.block.end, removes=(takeoff.run_id,))
            for takeoff in self._draft.takeoffs
        ]

        for placement in self._draft.placements:
            run_ids = (placement.run_id,)
            removal = placement.removal
            actions.append(
                _Action(
                    placement.loading_start - placement.swap,
                    placement.start,
                    starts=run_ids,
                    loads=placement.loads,
                )
            )
            actions.append(_Action(removal.begin, removal.end, removes=run_ids))

        return sorted(actions, key=lambda action: (action.begin, action.end, action.starts))

    def _visit(self, window: int, actions: list[_Action]) -> Visit:
        span = self._prepared.calendar.windows[window]

        return Visit(
            window_start_at=to_instant(span.begin),
            window_end_at=to_instant(span.end),
            first_action_at=to_instant(min(action.begin for action in actions)),
            last_action_at=to_instant(max(action.end for action in actions)),
            removes=tuple(run_id for action in actions for run_id in action.removes),
            starts=tuple(run_id for action in actions for run_id in action.starts),
            loads=tuple(load for action in actions for load in action.loads),
        )

    def _waiting(self) -> int:
        """Per printer, from now to its last removal: everything but printing and attended work."""
        waiting = 0

        for printer in self._prepared.printers:
            free_from = self._prepared.start

            for takeoff in self._draft.takeoffs:
                if takeoff.printer_id == printer.id:
                    free_from = takeoff.block.end

            for placement in self._draft.placements:
                if placement.printer_id == printer.id:
                    waiting += placement.loading_start - placement.swap - free_from
                    waiting += placement.removal.begin - placement.finish
                    free_from = placement.removal.end

        return waiting


class _Action:
    def __init__(
        self,
        begin: int,
        end: int,
        *,
        removes: tuple[str, ...] = (),
        starts: tuple[str, ...] = (),
        loads: tuple[SlotLoad, ...] = (),
    ) -> None:
        self.begin = begin
        self.end = end
        self.removes = removes
        self.starts = starts
        self.loads = loads
