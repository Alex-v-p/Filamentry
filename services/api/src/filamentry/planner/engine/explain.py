"""Why this plan won, which levels are proven, and which prints have no second chance."""

from decimal import Decimal

from filamentry.planner.engine.calendar import to_instant
from filamentry.planner.engine.drafts import Draft, Score
from filamentry.planner.engine.filament_screening import spool_shortfalls
from filamentry.planner.engine.material import Fit, Need, check_fit, to_grams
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

    if not prepared.problem.rules.prefer_daytime_finish:
        left_out.add(Level.NIGHT_FINISHES)

    return [level for level in Level if level not in left_out]


def level_results(
    prepared: Prepared, schedule: Schedule, has_soft_deadline: bool, has_clock_times: bool
) -> tuple[LevelResult, ...]:
    if schedule.best is None:
        return ()

    score = schedule.best.score
    fastest = schedule.fastest_finish
    values: dict[Level, int | Decimal | object] = {
        Level.SOFT_DEADLINES: score.late,
        Level.NIGHT_FINISHES: score.nights,
        Level.FASTEST_FINISH: None if fastest is None else to_instant(fastest),
        Level.VISITS: score.visits,
        Level.FINISH: to_instant(score.finish),
        Level.SPOOL_LOADS: score.loads,
        Level.UNUSABLE_LEFTOVERS: to_grams(score.unusable_mg),
    }
    needs_no_clock = {Level.SPOOL_LOADS, Level.UNUSABLE_LEFTOVERS}

    return tuple(
        LevelResult(level, values[level], level in schedule.proven)  # type: ignore[arg-type]
        if has_clock_times or level in needs_no_clock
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
    spools; runs after it may still move to another one.
    """
    if draft is None:
        return ()

    risks: list[RetryRisk] = []
    left = list(prepared.capacities)
    placements = draft.placements

    for position, placement in enumerate(placements):
        for _, portions in placement.portions:
            for portion in portions:
                left[portion.spool] -= portion.reserve_mg

        # The filament of this run is gone, so a second try has to fit beside the later runs.
        to_come = [later.run_id for later in placements[position:]]
        needs: list[Need] = prepared.needs(to_come)

        if check_fit(needs, left, meter.aside(_STEPS_PER_RETRY)) is not Fit.IMPOSSIBLE:
            continue

        own = [need for need in needs if need.run_id == placement.run_id]
        shortfalls = spool_shortfalls(prepared, needs, own, tuple(left), meter)
        risks.append(RetryRisk(placement.run_id, shortfalls))

    return tuple(risks)
