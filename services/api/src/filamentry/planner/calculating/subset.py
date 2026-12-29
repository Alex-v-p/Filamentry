"""Ask the existing solver about independent work. Keep every omitted copy in the plan."""

from collections.abc import Mapping
from dataclasses import replace
from uuid import UUID

from filamentry.planner.engine.types import PlanResult
from filamentry.planner.plan_contracts import LeftOut, LeftOutBy, PlanLeftOutReason
from filamentry.planner.problem.build import PlanQuestion
from filamentry.planner.problem.eligible import (
    BEFORE,
    CHANNELS,
    FIT,
    GRAMS,
    MATERIAL,
    ORDER,
    RULE,
    SLICE,
    TIME,
    eligible_problem,
)

_REASONS = {
    BEFORE: PlanLeftOutReason.WAITS_FOR_PLATE,
    FIT: PlanLeftOutReason.WAITS_FOR_PLATE,
    ORDER: PlanLeftOutReason.WAITS_FOR_PLATE,
    SLICE: PlanLeftOutReason.NEEDS_NEW_SLICE,
    GRAMS: PlanLeftOutReason.NO_ESTIMATE,
    TIME: PlanLeftOutReason.NO_ESTIMATE,
    RULE: PlanLeftOutReason.DEADLINE,
    MATERIAL: PlanLeftOutReason.NO_SPOOL,
    CHANNELS: PlanLeftOutReason.NOT_FOUND,
}


def subset(question: PlanQuestion, excluded: Mapping[str, str] | None = None) -> PlanQuestion:
    # A blocker can also name an active print. Only future runs can be left out.
    future = {run.id for run in question.problem.runs}
    affected = {key: why for key, why in (excluded or {}).items() if key in future}
    problem, waiting = eligible_problem(question.problem, affected)
    left_out = dict(question.left_out)
    for key, reason in waiting.items():
        run_id = UUID(key)
        facts = question.figures[run_id]
        if reason in (TIME, GRAMS) and facts.estimate_id is None:
            # The normal plan reader knows why these figures no longer count.
            continue

        left_out[run_id] = LeftOut(
            LeftOutBy.PLANNER,
            _REASONS[reason],
            waits_for_run_id=question.book.fit_check_before(run_id),
        )

    return replace(question, problem=problem, left_out=left_out)


def conflicts(result: PlanResult) -> dict[str, str]:
    return {
        key: RULE
        for blocker in result.blockers
        if blocker.blocks_everything
        for key in blocker.run_ids
    }


def check_coverage(question: PlanQuestion, result: PlanResult) -> None:
    """Never turn a repeated, missing or foreign solver answer into a commitment."""
    expected = {one.id for one in question.problem.runs}
    answered = [one.run_id for one in (*result.planned, *result.unplaced)]
    if len(answered) != len(expected) or set(answered) != expected:
        raise ValueError("The schedule did not account for every plate exactly once.")
