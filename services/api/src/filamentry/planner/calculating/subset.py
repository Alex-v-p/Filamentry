"""Ask the existing solver about independent work. Keep every omitted copy in the plan."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import replace
from uuid import UUID

from filamentry.planner.engine.run_rules import order_pairs
from filamentry.planner.engine.types import PlanningProblem, PlanResult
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


def subset(
    question: PlanQuestion,
    excluded: Mapping[str, str] | None = None,
    *,
    preview_misfit: bool = False,
) -> PlanQuestion:
    # A blocker can also name an active print. Only future runs can be left out.
    future = {run.id for run in question.problem.runs}
    affected = {key: why for key, why in (excluded or {}).items() if key in future}
    problem, waiting = eligible_problem(
        question.problem, affected, for_schedule=True, preview_misfit=preview_misfit
    )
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


def has_independent_work(problem: PlanningProblem, blocked: set[str]) -> bool:
    """Keep the original must-rule explanation for a single connected build.

    Dropping the plate that failed and showing only its own test prints can make a
    broken schedule appear successful. Retry when there is also unrelated work.
    """
    pairs = {(edge.before, edge.after) for edge in problem.dependencies} | order_pairs(problem)
    for gate in problem.gates:
        pairs.update((test, later) for test in gate.tests for later in gate.dependents)

    neighbours: defaultdict[str, set[str]] = defaultdict(set)
    for before, after in pairs:
        neighbours[before].add(after)
        neighbours[after].add(before)

    related = set(blocked)
    pending = list(related)
    while pending:
        others = neighbours[pending.pop()] - related
        related.update(others)
        pending.extend(others)

    return any(run.id not in related for run in problem.runs)


def check_coverage(question: PlanQuestion, result: PlanResult) -> None:
    """Never turn a repeated, missing or foreign solver answer into a commitment."""
    expected = {one.id for one in question.problem.runs}
    answered = [one.run_id for one in result.planned]
    answered.extend(one.run_id for one in result.unplaced)
    if len(answered) != len(expected) or set(answered) != expected:
        raise ValueError("The schedule did not account for every plate exactly once.")
