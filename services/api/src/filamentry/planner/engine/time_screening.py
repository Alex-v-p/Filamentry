"""Runs that the owner's hours or the nights make impossible, whatever the other runs do."""

from collections.abc import Collection

from filamentry.planner.engine.build_timing import loaded_spools
from filamentry.planner.engine.calendar import AttendedHours
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.types import Blocker, BlockerKind, GateState, Run


def time_blocker(prepared: Prepared, run: Run, run_ids: Collection[str]) -> Blocker | None:
    """``run_ids`` are the runs that may be planned: they can load spools this run needs too."""
    calendar = prepared.calendar
    hours = calendar.attended_hours(no_overnight_swaps=prepared.no_swaps_at_night(run.id))
    allowances = prepared.problem.allowances

    lead = unavoidable_loads(prepared, run, run_ids) * allowances.loading_s

    if _starts_after_a_swap(prepared, run, run_ids):
        lead += allowances.handling_s

    # Each of these has to fit inside one window. The others can wait for the next one.
    attended_work = (
        (allowances.handling_s, hours),
        (lead, hours),
        (_longest_review(prepared, run), calendar.attended),
    )

    for needed, available in attended_work:
        if not available.segments or available.longest < needed:
            return Blocker(
                BlockerKind.OPERATOR_WINDOWS,
                (run.id,),
                needed_s=needed,
                available_s=available.longest,
            )

    duration = run.duration_s or 0

    if prepared.no_running_at_night(run) and calendar.sleeps:
        awake = calendar.longest_awake_print(hours, lead)

        if duration > awake:
            return Blocker(
                BlockerKind.NO_OVERNIGHT_RUNNING, (run.id,), needed_s=duration, available_s=awake
            )

    if run.id in prepared.start_pins and not _pin_is_possible(prepared, run, hours):
        return Blocker(BlockerKind.START_PIN, (run.id,))

    return None


def unavoidable_loads(prepared: Prepared, run: Run, run_ids: Collection[str]) -> int:
    """At least this many spools go in right before this run, on any printer that can take it."""
    others = set(run_ids) - prepared.with_dependents([run.id])
    left_by_others = {spool for need in prepared.needs(others) for spool in need.spools}

    return min(
        (
            _loads_on(prepared, run, left_by_others | loaded_spools(prepared, printer))
            for printer in prepared.printers_for(run)
        ),
        default=0,
    )


def _starts_after_a_swap(prepared: Prepared, run: Run, run_ids: Collection[str]) -> bool:
    """Every start follows a swap, or this run is certainly the first on a printer that does."""
    if prepared.problem.allowances.swap_before_every_start:
        return True

    if prepared.active or set(run_ids) - prepared.with_dependents([run.id]):
        return False

    return all(printer.swap_before_first for printer in prepared.printers_for(run))


def _loads_on(prepared: Prepared, run: Run, may_be_there: set[int]) -> int:
    choices = [set(prepared.accepted_spools(run, need)) for need in run.channels if need.reserve_g]
    counted: set[int] = set()
    loads = 0

    # Channels that could share a spool count once, so this never says too much.
    for spools in sorted(choices, key=lambda choice: (len(choice), sorted(choice))):
        if spools and not spools & (may_be_there | counted):
            counted |= spools
            loads += 1

    return loads


def most_loading_s(prepared: Prepared, run: Run) -> int:
    """Loading time when none of the run's spools is in a slot yet."""
    return _loads_on(prepared, run, set()) * prepared.problem.allowances.loading_s


def _longest_review(prepared: Prepared, run: Run) -> int:
    return max(
        (
            gate.review_s
            for gate in prepared.problem.gates
            if gate.state is GateState.PENDING and run.id in gate.dependents
        ),
        default=0,
    )


def _pin_is_possible(prepared: Prepared, run: Run, hours: AttendedHours) -> bool:
    pinned = prepared.start_pins[run.id]

    if pinned > prepared.calendar.horizon_end:
        # Too far away to say anything about it. The search will not find a plan either.
        return True

    if pinned < prepared.start or not hours.contains(pinned, pinned):
        return False

    if not prepared.no_running_at_night(run):
        return True

    return prepared.calendar.sleep_during(pinned, pinned + (run.duration_s or 0)) is None
