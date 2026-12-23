"""The problem with one thing changed. Each function returns a new problem and touches nothing."""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from decimal import ROUND_CEILING, Decimal

from filamentry.planner.engine.reserve import reserve_grams
from filamentry.planner.engine.types import (
    ChannelNeed,
    Dependency,
    FilamentMatch,
    OrderPin,
    PlannedRun,
    PlanningProblem,
    Run,
    Spool,
    SpoolPin,
)

_MILLIGRAM = Decimal("0.001")

# A spool that does not exist yet. Its id never leaves the engine.
NEW_SPOOL_ID = "new-spool"


def with_run(
    problem: PlanningProblem, run_id: str, change: Callable[[Run], Run]
) -> PlanningProblem:
    runs = tuple(change(run) if run.id == run_id else run for run in problem.runs)

    return replace(problem, runs=runs)


def without_run(problem: PlanningProblem, run_id: str) -> PlanningProblem:
    """Only for a run nothing waits for: leaving out a test would quietly open its gate."""
    return _with_runs_for(problem, run_id, ())


def with_accepted_filament(
    problem: PlanningProblem, run_id: str, channel: int, match: FilamentMatch
) -> PlanningProblem:
    def accept(run: Run) -> Run:
        channels = tuple(
            replace(need, alternatives=(*need.alternatives, match))
            if need.channel == channel
            else need
            for need in run.channels
        )

        return replace(run, channels=channels)

    return with_run(problem, run_id, accept)


def with_new_spool(problem: PlanningProblem, need: ChannelNeed, grams: Decimal) -> PlanningProblem:
    spool = Spool(NEW_SPOOL_ID, NEW_SPOOL_ID, need.material, need.colour, grams)

    return replace(problem, spools=(*problem.spools, spool))


def without_spool_pins(problem: PlanningProblem, run_id: str) -> PlanningProblem:
    pins = tuple(pin for pin in problem.spool_pins if pin.run_id != run_id)

    return replace(problem, spool_pins=pins)


def with_pin_moved(
    problem: PlanningProblem, run_id: str, channel: int, spool_id: str
) -> PlanningProblem:
    """Points an existing pin at another spool. Without a pin nothing changes."""
    pins = tuple(
        replace(pin, spool_id=spool_id) if (pin.run_id, pin.channel) == (run_id, channel) else pin
        for pin in problem.spool_pins
    )

    return replace(problem, spool_pins=pins)


def without_start_pin(problem: PlanningProblem, run_id: str) -> PlanningProblem:
    pins = tuple(pin for pin in problem.start_pins if pin.run_id != run_id)

    return replace(problem, start_pins=pins)


def with_deadline_at(problem: PlanningProblem, deadline_id: str, at: datetime) -> PlanningProblem:
    deadlines = tuple(
        replace(deadline, at=at) if deadline.id == deadline_id else deadline
        for deadline in problem.deadlines
    )

    return replace(problem, deadlines=deadlines)


def after_weighing(
    problem: PlanningProblem,
    planned: tuple[PlannedRun, ...],
    *,
    spool_id: str,
    released_g: Decimal,
    after: tuple[str, ...],
    run_id: str,
) -> PlanningProblem:
    """The spool turns out to hold the margin that ``after`` did not use.

    The other runs keep the spool they have in the plan, so that nothing but ``run_id`` counts on
    filament that is only certain after the weigh-in.
    """
    pinned = {(pin.run_id, pin.channel) for pin in problem.spool_pins}
    pins = [
        SpoolPin(item.run_id, channel.channel, channel.uses[0].spool_id)
        for item in planned
        for channel in item.channels
        if len(channel.uses) == 1 and (item.run_id, channel.channel) not in pinned
    ]
    spools = tuple(
        replace(spool, available_g=(spool.available_g or Decimal(0)) + released_g)
        if spool.id == spool_id
        else spool
        for spool in problem.spools
    )

    return replace(
        problem,
        spools=spools,
        spool_pins=(*problem.spool_pins, *pins),
        dependencies=(*problem.dependencies, *(Dependency(run, run_id) for run in after)),
    )


def with_split_run(problem: PlanningProblem, run: Run, parts: int) -> PlanningProblem:
    """Equal shares of grams and time. A real slice will differ: every plate has its own start."""
    channels = tuple(_share_of(problem, need, parts) for need in run.channels)
    duration = None if run.duration_s is None else -(-run.duration_s // parts)
    pieces = tuple(
        replace(
            run,
            id=f"{run.id}/{number}",
            label=f"{run.label} {number}/{parts}",
            channels=channels,
            duration_s=duration,
        )
        for number in range(1, parts + 1)
    )

    return _with_runs_for(problem, run.id, pieces)


def _share_of(problem: PlanningProblem, need: ChannelNeed, parts: int) -> ChannelNeed:
    if need.grams is None:
        return need

    grams = (need.grams / parts).quantize(_MILLIGRAM, rounding=ROUND_CEILING)

    return replace(need, grams=grams, reserve_g=reserve_grams(grams, problem.reserve))


def _with_runs_for(
    problem: PlanningProblem, run_id: str, instead: tuple[Run, ...]
) -> PlanningProblem:
    """Replaces a run everywhere it is named."""
    new_ids = tuple(run.id for run in instead)

    def named(run_ids: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(new_id for old in run_ids for new_id in (new_ids if old == run_id else (old,)))

    return replace(
        problem,
        runs=(*(run for run in problem.runs if run.id != run_id), *instead),
        dependencies=tuple(
            Dependency(before, after)
            for item in problem.dependencies
            for before in named((item.before,))
            for after in named((item.after,))
        ),
        gates=tuple(
            replace(gate, tests=named(gate.tests), dependents=named(gate.dependents))
            for gate in problem.gates
        ),
        spool_pins=tuple(
            replace(pin, run_id=new_id)
            for pin in problem.spool_pins
            for new_id in named((pin.run_id,))
        ),
        order_pins=tuple(OrderPin(named(pin.run_ids)) for pin in problem.order_pins),
        start_pins=tuple(pin for pin in problem.start_pins if pin.run_id != run_id),
        deadlines=tuple(
            replace(deadline, run_ids=named(deadline.run_ids)) for deadline in problem.deadlines
        ),
    )
