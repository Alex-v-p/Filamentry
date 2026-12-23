"""What a choice of optional runs means for the other runs and for how sure the plan is."""

from dataclasses import replace

from filamentry.planner.engine.one_printer import Schedule
from filamentry.planner.engine.optional_runs import OptionalRuns
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.selection import Selection
from filamentry.planner.engine.types import BlockerKind, Level, Unplaced, UnplacedReason


def short_on_filament(
    prepared: Prepared, selection: Selection, planned: set[str]
) -> frozenset[str]:
    """Optional runs that only lack filament, or only wait for such a run."""
    lacks_filament = {
        run_id
        for blocker in selection.blockers
        if blocker.kind in {BlockerKind.SPOOL_CAPACITY, BlockerKind.SPOOL_IN_USE}
        for run_id in blocker.run_ids
    }
    waits = {
        run_id
        for run_id, unplaced in selection.unplaced.items()
        if unplaced.reason is UnplacedReason.WAITS_FOR_UNPLACED
    }
    possible = (lacks_filament | waits) - prepared.needed

    return frozenset(
        run_id
        for run_id in possible
        if prepared.with_all_before(run_id) & set(prepared.runs) <= planned | possible
    )


def settle(
    selection: Selection, candidates: set[str], short_before: frozenset[str], choice: OptionalRuns
) -> None:
    """The chosen optional runs go in, and the others stay out for lack of time."""
    selection.take_back(short_before & choice.run_ids)

    for run_id in sorted(candidates - choice.run_ids):
        selection.run_ids.discard(run_id)
        selection.unplaced[run_id] = Unplaced(run_id, UnplacedReason.OPTIONAL_NO_TIME)

    selection.run_ids |= choice.run_ids


def with_run_levels(
    schedule: Schedule, selection: Selection, *, optional_is_proven: bool = True
) -> Schedule:
    """Each level is only proven when the levels above it are."""
    if schedule.best is None:
        return schedule

    stopped_by_a_rule = any(blocker.blocks_everything for blocker in selection.blockers)
    proven = set(schedule.proven)

    if selection.most_is_proven and not stopped_by_a_rule:
        proven.add(Level.NEEDED_PLANNED)
    else:
        proven.clear()

    if optional_is_proven and Level.SOFT_DEADLINES in proven:
        proven.add(Level.OPTIONAL_PLANNED)
    else:
        proven &= {Level.NEEDED_PLANNED, Level.SOFT_DEADLINES}

    return replace(schedule, proven=frozenset(proven))
