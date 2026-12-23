"""The most optional runs that leave the needed ones as good as they can be."""

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from itertools import combinations
from typing import NamedTuple

from filamentry.planner.engine.material import Fit, check_fit
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.types import GateState

# Each question is a search of its own. After this many the best answer so far has to do.
_MOST_QUESTIONS = 40
_LEAST_STEPS = 2_000


class Lateness(NamedTuple):
    """How late a set of runs is at best."""

    seconds: int | None  # None: no plan was found for it
    is_proven: bool


type LeastLate = Callable[[set[str], Meter], Lateness]


@dataclass(frozen=True)
class OptionalRuns:
    run_ids: frozenset[str]
    late: int | None  # with these runs; None: the needed runs can't be planned with any choice
    proven: bool  # no other choice is less late, adds more runs, or as many with lower ranks


def budget_for_choices(meter: Meter) -> Meter:
    return meter.aside(max(_LEAST_STEPS, meter.max_steps // 2))


def another_run_can_help(prepared: Prepared) -> bool:
    """Whether the other runs can be less late, or only possible, because one more is planned.

    Normally an extra run only takes time. It can help by filling a place before a pinned one, by
    leaving a spool in a slot, and by taking a print off the bed: when every swap belongs to the
    next start, a print stays there until another one can go.
    """
    problem = prepared.problem
    waits_until_off_the_bed = any(not deadline.at_finish for deadline in problem.deadlines) or any(
        gate.state is GateState.PENDING and gate.review_s for gate in problem.gates
    )

    return (
        bool(problem.place_pins)
        or problem.allowances.loading_s > 0
        or (problem.allowances.swap_before_every_start and waits_until_off_the_bed)
    )


# --- When an extra run never helps the others ----------------------------------------------------


def most_optional_runs(
    prepared: Prepared,
    planned: set[str],
    candidates: set[str],
    allowed_late: int,
    least_late: LeastLate,
    meter: Meter,
) -> OptionalRuns:
    """``allowed_late`` is what the planned runs are late without any of the candidates.

    What fails alone fails in company too, so only the runs that can be added alone are combined.
    """
    questions = _Questions(prepared, planned, least_late, meter)
    choices = _Choices(prepared, candidates)

    def is_as_good(optional: set[str]) -> bool:
        return questions.is_within(optional, allowed_late)

    possible = [run_id for run_id in choices.ordered if is_as_good(choices.with_needs[run_id])]
    exclusions_are_proven = questions.all_proven or len(possible) == len(choices.ordered)
    greedy: set[str] = set()

    for run_id in possible:
        together = greedy | choices.with_needs[run_id]

        if together == greedy or is_as_good(together):
            greedy = together

    questions.all_proven = exclusions_are_proven

    # A short search can miss a plan for a run alone and find one for a run that waits for it.
    pool = set[str]().union(*(choices.with_needs[run_id] for run_id in possible))

    for chosen in choices.larger_first(pool):
        if chosen == greedy:
            break

        if questions.asked >= _MOST_QUESTIONS or not meter.spend():
            questions.all_proven = False
            break

        if choices.is_whole(chosen) and is_as_good(chosen):
            greedy = chosen
            break

    return OptionalRuns(frozenset(greedy), allowed_late, questions.all_proven)


# --- When it can help ----------------------------------------------------------------------------


def least_late_runs(
    prepared: Prepared,
    planned: set[str],
    candidates: set[str],
    least_late: LeastLate,
    meter: Meter,
    known: Mapping[frozenset[str], Lateness],
) -> OptionalRuns:
    """The least time late with any choice, and then the most optional runs.

    ``known`` holds answers the caller has already, per set of optional runs. A few promising
    sets come first, because on a large plan there is only time for some of them.
    """
    questions = _Questions(prepared, planned, least_late, meter, known)
    choices = _Choices(prepared, candidates)

    _add_one_by_one(questions, choices)
    _drop_one_by_one(questions, choices)

    questions.all_proven = True

    for chosen in choices.larger_first(candidates, also_none=True):
        if not meter.spend():
            questions.all_proven = False
            break

        if not choices.is_whole(chosen):
            continue

        best = questions.best(choices)

        # Nothing is less late than on time, and the larger sets have all been looked at.
        if best is not None and best.late == 0 and best.run_ids == chosen:
            break

        if questions.asked >= _MOST_QUESTIONS and not questions.is_answered(chosen):
            questions.all_proven = False
            break

        questions.late(chosen)

    return questions.best(choices) or OptionalRuns(frozenset(), None, questions.all_proven)


def _add_one_by_one(questions: _Questions, choices: _Choices) -> None:
    kept: set[str] = set()

    for run_id in choices.ordered:
        together = kept | choices.with_needs[run_id]

        if questions.asked >= _MOST_QUESTIONS:
            return

        if questions.is_as_good_as(together, kept):
            kept = together


def _drop_one_by_one(questions: _Questions, choices: _Choices) -> None:
    kept = set(choices.ordered)

    for run_id in reversed(choices.ordered):
        fewer = {other for other in kept if run_id not in choices.with_needs[other]}

        if questions.asked >= _MOST_QUESTIONS:
            return

        if not questions.is_as_good_as(kept, fewer):
            kept = fewer


# --- Shared --------------------------------------------------------------------------------------


class _Choices:
    """The candidates by rank, each with the other candidates it cannot do without."""

    def __init__(self, prepared: Prepared, candidates: set[str]) -> None:
        self._by_rank = prepared.by_rank
        self.ordered = sorted(candidates, key=lambda run_id: prepared.by_rank[run_id])
        self.with_needs = {
            run_id: set(prepared.with_all_before(run_id)) & candidates for run_id in candidates
        }

    def larger_first(self, pool: set[str], *, also_none: bool = False) -> Iterator[set[str]]:
        """Every set, within a size the lowest ranks first. The empty one only when asked."""
        ordered = [run_id for run_id in self.ordered if run_id in pool]

        for size in range(len(ordered), -1 if also_none else 0, -1):
            for chosen in combinations(ordered, size):
                yield set(chosen)

    def is_whole(self, chosen: set[str]) -> bool:
        """Nothing in it waits for a candidate that is left out."""
        return all(self.with_needs[run_id] <= chosen for run_id in chosen)

    def ranks(self, chosen: frozenset[str]) -> list[int]:
        return sorted(self._by_rank[run_id] for run_id in chosen)


class _Questions:
    """How late the planned runs are together with a set of optional ones. Asked once per set."""

    def __init__(
        self,
        prepared: Prepared,
        planned: set[str],
        least_late: LeastLate,
        meter: Meter,
        known: Mapping[frozenset[str], Lateness] | None = None,
    ) -> None:
        self._prepared = prepared
        self._planned = planned
        self._least_late = least_late
        self._meter = meter
        self._steps = max(_LEAST_STEPS, meter.max_steps // 10)
        self._answers: dict[frozenset[str], Lateness] = dict(known or {})
        self.asked = 0  # searches for start times: that is the slow part
        self.all_proven = True  # every answer so far is certain

    def is_answered(self, optional: set[str]) -> bool:
        return frozenset(optional) in self._answers

    def late(self, optional: set[str]) -> int | None:
        answer = self._look_up(optional)
        self.all_proven &= answer.is_proven or answer.seconds == 0

        return answer.seconds

    def is_within(self, optional: set[str], allowed_late: int) -> bool:
        answer = self._look_up(optional)
        is_good = answer.seconds is not None and answer.seconds <= allowed_late
        self.all_proven &= is_good or answer.is_proven

        return is_good

    def is_as_good_as(self, one: set[str], other: set[str]) -> bool:
        """Also when there is no plan for either."""
        late = self.late(one)
        other_late = self.late(other)

        return other_late is None or (late is not None and late <= other_late)

    def best(self, choices: _Choices) -> OptionalRuns | None:
        """The least late of the sets asked about, then the largest, then the lowest ranks."""
        found = [
            (answer.seconds, -len(run_ids), choices.ranks(run_ids), run_ids)
            for run_ids, answer in self._answers.items()
            if answer.seconds is not None
        ]

        if not found:
            return None

        late, _, _, run_ids = min(found, key=lambda item: item[:3])

        return OptionalRuns(run_ids, late, self.all_proven)

    def _look_up(self, optional: set[str]) -> Lateness:
        key = frozenset(optional)

        if key not in self._answers:
            self._answers[key] = self._ask(self._planned | optional)

        return self._answers[key]

    def _ask(self, run_ids: set[str]) -> Lateness:
        needs = self._prepared.needs(run_ids)
        fit = check_fit(needs, self._prepared.capacities, self._meter.part(self._steps))

        if fit is not Fit.FITS:
            return Lateness(None, fit is Fit.IMPOSSIBLE)

        if self._meter.exhausted:
            return Lateness(None, False)

        self.asked += 1

        return self._least_late(run_ids, self._meter.part(self._steps))
