"""Why this plan won, which levels are proven, and which prints have no second chance."""

from dataclasses import replace
from datetime import datetime

from filamentry.planner.engine.calendar import to_instant
from filamentry.planner.engine.drafts import Draft, Score
from filamentry.planner.engine.filament_screening import spool_shortfalls
from filamentry.planner.engine.material import Fit, Need, Shelf, Stock, check_fit
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.one_printer import Schedule
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.types import (
    Level,
    LevelResult,
    RetryRisk,
    WinReason,
    WinReasonKind,
)

_STEPS_PER_RETRY = 5_000


def ranked_levels(prepared: Prepared, has_soft_deadline: bool) -> list[Level]:
    """The levels that count for this problem."""
    left_out: set[Level] = set()

    if not has_soft_deadline:
        left_out.add(Level.SOFT_DEADLINES)

    rules = prepared.problem.rules

    if prepared.needed == set(prepared.runs):
        left_out.add(Level.OPTIONAL_PLANNED)

    if not rules.prefer_daytime_finish:
        left_out.add(Level.NIGHT_FINISHES)

    if not rules.fewer_loads:
        left_out.add(Level.SPOOL_LOADS)

    if not rules.avoid_leftovers:
        left_out.add(Level.UNUSABLE_LEFTOVERS)

    if not prepared.problem.accepted:
        left_out |= {Level.MOVED_PLACES, Level.MOVED_SPOOLS}

    levels = [level for level in Level if level not in left_out]

    if rules.leftovers_first and {Level.MOVED_PLACES, Level.UNUSABLE_LEFTOVERS} <= set(levels):
        levels.remove(Level.UNUSABLE_LEFTOVERS)
        levels.insert(levels.index(Level.MOVED_PLACES), Level.UNUSABLE_LEFTOVERS)

    return levels


def level_results(
    prepared: Prepared, schedule: Schedule, has_soft_deadline: bool, has_clock_times: bool
) -> tuple[LevelResult, ...]:
    if schedule.best is None:
        return ()

    score = schedule.best.score
    # With a run that has no times, nobody knows when the whole plan ends.
    has_an_end = not schedule.best.draft.undated
    fastest = schedule.fastest_finish if has_an_end else None
    planned = {item.run_id for item in schedule.best.draft.placements}
    planned |= {item.run_id for item in schedule.best.draft.undated}
    values: dict[Level, int | datetime | None] = {
        Level.NEEDED_PLANNED: len(planned & prepared.needed),
        Level.SOFT_DEADLINES: score.late,
        Level.OPTIONAL_PLANNED: len(planned - prepared.needed),
        Level.NIGHT_FINISHES: score.nights,
        Level.FASTEST_FINISH: None if fastest is None else to_instant(fastest),
        Level.VISITS: score.visits,
        Level.FINISH: to_instant(score.finish) if has_an_end else None,
        Level.SPOOL_LOADS: score.loads,
        Level.UNUSABLE_LEFTOVERS: score.leftovers,
        Level.MOVED_PLACES: score.moved_places,
        Level.MOVED_SPOOLS: score.moved_spools,
    }
    about_time = {
        Level.SOFT_DEADLINES,
        Level.NIGHT_FINISHES,
        Level.FASTEST_FINISH,
        Level.VISITS,
        Level.FINISH,
    }

    return tuple(
        LevelResult(level, values[level], level in schedule.proven)
        if has_clock_times or level not in about_time
        else LevelResult(level, None, False)
        for level in ranked_levels(prepared, has_soft_deadline)
    )


def win_reasons(
    prepared: Prepared, schedule: Schedule, has_soft_deadline: bool
) -> tuple[WinReason, ...]:
    if schedule.best is None or schedule.fastest_finish is None:
        return ()

    score = schedule.best.score
    reasons: list[WinReason] = []

    if has_soft_deadline and score.late:
        reasons.append(WinReason(WinReasonKind.SOFT_DEADLINES_LATE, late_s=score.late))
    elif has_soft_deadline:
        reasons.append(WinReason(WinReasonKind.SOFT_DEADLINES_MET))

    if prepared.problem.rules.prefer_daytime_finish and not score.nights:
        reasons.append(WinReason(WinReasonKind.AVOIDS_NIGHT_FINISHES))

    reasons += _finish_reasons(prepared, schedule, score)

    return tuple(reasons)


def _finish_reasons(prepared: Prepared, schedule: Schedule, score: Score) -> list[WinReason]:
    later = score.finish - (schedule.fastest_finish or score.finish)

    if later > 0:
        saved = (schedule.fastest_visits or score.visits) - score.visits
        return [WinReason(WinReasonKind.SAVES_VISITS, later_s=later, visits_saved=saved)]

    reasons = [WinReason(WinReasonKind.FASTEST)]

    if prepared.problem.rules.finish_tolerance_s and Level.VISITS in schedule.proven:
        reasons.append(WinReason(WinReasonKind.NO_VISIT_SAVED))

    return reasons


def retry_risks(prepared: Prepared, draft: Draft | None, meter: Meter) -> tuple[RetryRisk, ...]:
    """Runs whose failure leaves no spool that can hold a second try beside the later runs.

    Worst case: the failed print took everything it reserved. Runs before it have used their own
    spools; runs after it may still move to another one. The second try is a new run, so it keeps
    nothing that the first one held.
    """
    if draft is None:
        return ()

    risks: list[RetryRisk] = []
    shelf = Shelf(prepared.capacities)
    held = {need.key: need for need in prepared.needs(item.run_id for item in draft.placements)}
    placements = draft.placements
    undated = [item.run_id for item in draft.undated]

    for position, placement in enumerate(placements):
        for channel, portions in placement.portions:
            shelf.take(held[(placement.run_id, channel)], portions)

        # The filament of this run is gone, so a second try has to fit beside the later runs.
        to_come = [later.run_id for later in placements[position:]] + undated
        needs: list[Need] = [
            replace(need, held=()) if need.run_id == placement.run_id else need
            for need in prepared.needs(to_come)
        ]
        stock = Stock(*shelf.state())

        if check_fit(needs, stock, meter.aside(_STEPS_PER_RETRY)) is not Fit.IMPOSSIBLE:
            continue

        own = [need for need in needs if need.run_id == placement.run_id]
        shortfalls, _ = spool_shortfalls(prepared, needs, own, stock, meter)
        risks.append(RetryRisk(placement.run_id, shortfalls))

    return tuple(risks)
