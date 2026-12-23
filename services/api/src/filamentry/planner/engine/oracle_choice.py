"""Which runs to plan, by trying every set: the answer for problems where not everything fits.

Like ``oracle``, only for tiny problems whose runs are ready to plan. Must rules on time are left
to ``oracle``: here a needed run only stays out for lack of filament.
"""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from itertools import combinations

from filamentry.planner.engine.oracle import OracleAnswer, enumerate_best
from filamentry.planner.engine.types import PlanningProblem


@dataclass(frozen=True)
class BestChoice:
    run_ids: frozenset[str]
    answer: OracleAnswer | None  # None: nothing can be planned


def choose_and_enumerate(problem: PlanningProblem, *, windows_ahead: int = 2) -> BestChoice:
    """The most needed runs, then the least time late, then the most optional runs."""
    waits_for = _waits_for(problem)
    needed = {run.id for run in problem.runs if not run.optional}

    for _ in problem.runs:
        needed |= {before for run_id in needed for before in waits_for.get(run_id, set())}

    optional = {run.id for run in problem.runs} - needed

    for kept in (*_sets(problem, needed), frozenset[str]()):
        best = BestChoice(kept, None)

        # An optional run can be what makes the needed ones possible, or less late.
        for extra in (*_sets(problem, optional), frozenset[str]()):
            if not kept | extra and not problem.active:
                # Every choice so far is late, and planning nothing is not.
                return BestChoice(frozenset(), None)

            answer = _solve(problem, waits_for, kept | extra, windows_ahead)

            if answer is None:
                continue

            if best.answer is None or answer.seconds_late < best.answer.seconds_late:
                best = BestChoice(kept | extra, answer)

            if answer.seconds_late == 0:
                break

        if best.answer is not None:
            return best

    return BestChoice(frozenset(), None)


def _sets(problem: PlanningProblem, run_ids: set[str]) -> Iterator[frozenset[str]]:
    """Largest first; of equal size the one with the lowest ranks first. Never the empty set."""
    ordered = sorted(
        (run for run in problem.runs if run.id in run_ids), key=lambda run: (run.rank, run.id)
    )

    for size in range(len(ordered), 0, -1):
        for chosen in combinations(ordered, size):
            yield frozenset(run.id for run in chosen)


def _solve(
    problem: PlanningProblem,
    waits_for: dict[str, set[str]],
    run_ids: frozenset[str],
    windows_ahead: int,
) -> OracleAnswer | None:
    if any(not waits_for.get(run_id, set()) <= run_ids for run_id in run_ids):
        return None

    return enumerate_best(
        replace(
            problem,
            runs=tuple(run for run in problem.runs if run.id in run_ids),
            place_pins=tuple(pin for pin in problem.place_pins if pin.run_id in run_ids),
        ),
        windows_ahead=windows_ahead,
    )


def _waits_for(problem: PlanningProblem) -> dict[str, set[str]]:
    before: dict[str, set[str]] = {}

    for item in problem.dependencies:
        before.setdefault(item.after, set()).add(item.before)

    for gate in problem.gates:
        for dependent in gate.dependents:
            before.setdefault(dependent, set()).update(gate.tests)

    return before
