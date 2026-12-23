"""The most optional runs that leave the needed ones as good as they are without them."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from itertools import combinations

from filamentry.planner.engine.material import Fit, check_fit
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.prepare import Prepared

# Each question is a search of its own. After this many the best answer so far has to do.
_MOST_QUESTIONS = 40
_LEAST_STEPS = 2_000

# The least seconds late of a set of runs (None: it cannot be planned), and whether that is proven.
type LeastLate = Callable[[set[str], Meter], tuple[int | None, bool]]


@dataclass(frozen=True)
class OptionalRuns:
    run_ids: frozenset[str]
    proven: bool  # no other choice adds more runs, or as many with lower ranks


def most_optional_runs(
    prepared: Prepared,
    planned: set[str],
    candidates: set[str],
    allowed_late: int,
    least_late: LeastLate,
    meter: Meter,
) -> OptionalRuns:
    questions = _Questions(prepared, planned, allowed_late, least_late, meter)
    ordered = sorted(candidates, key=lambda run_id: prepared.by_rank[run_id])

    # Adding a run never helps the others, so what fails alone fails in company. Places and
    # spools that another run leaves in a slot are the exceptions: there it is only a guess.
    problem = prepared.problem
    is_monotone = not problem.place_pins and not problem.allowances.loading_s
    possible = [
        run_id
        for run_id in ordered
        if questions.is_as_good(_with_what_it_needs(prepared, run_id, candidates))
    ]
    singles_are_proven = is_monotone and questions.all_proven
    greedy: set[str] = set()

    for run_id in possible:
        together = greedy | _with_what_it_needs(prepared, run_id, candidates)

        if together == greedy or questions.is_as_good(together):
            greedy = together

    questions.all_proven = singles_are_proven or len(possible) == len(ordered)

    for chosen in _better_sets(prepared, possible, greedy):
        if questions.asked >= _MOST_QUESTIONS or not meter.spend():
            return OptionalRuns(frozenset(greedy), proven=False)

        if questions.is_as_good(chosen):
            return OptionalRuns(frozenset(chosen), questions.all_proven)

    return OptionalRuns(frozenset(greedy), questions.all_proven)


class _Questions:
    def __init__(
        self,
        prepared: Prepared,
        planned: set[str],
        allowed_late: int,
        least_late: LeastLate,
        meter: Meter,
    ) -> None:
        self._prepared = prepared
        self._planned = planned
        self._allowed_late = allowed_late
        self._least_late = least_late
        self._meter = meter
        self._steps = max(_LEAST_STEPS, meter.max_steps // 10)
        self._answers: dict[frozenset[str], tuple[bool, bool]] = {}
        self.asked = 0  # searches for start times: that is the slow part
        self.all_proven = True  # every "no" so far is certain

    def is_as_good(self, optional: set[str]) -> bool:
        key = frozenset(optional)

        if key not in self._answers:
            self._answers[key] = self._answer(self._planned | optional)

        is_good, is_certain = self._answers[key]
        self.all_proven &= is_certain

        return is_good

    def _answer(self, run_ids: set[str]) -> tuple[bool, bool]:
        needs = self._prepared.needs(run_ids)
        fit = check_fit(needs, self._prepared.capacities, self._meter.part(self._steps))

        if fit is not Fit.FITS:
            return False, fit is Fit.IMPOSSIBLE

        if self._meter.exhausted:
            return False, False

        self.asked += 1
        late, is_proven = self._least_late(run_ids, self._meter.part(self._steps))
        is_good = late is not None and late <= self._allowed_late

        return is_good, is_good or is_proven


def _better_sets(prepared: Prepared, possible: list[str], found: set[str]) -> Iterator[set[str]]:
    """Larger sets first, and within a size the lowest ranks first, until the one found.

    A set that lacks what one of its runs waits for stands for the set with it.
    """
    for size in range(len(possible), 0, -1):
        for chosen in combinations(possible, size):
            if set(chosen) == found:
                return

            together = set(chosen)

            for run_id in chosen:
                together |= _with_what_it_needs(prepared, run_id, set(possible))

            yield together


def _with_what_it_needs(prepared: Prepared, run_id: str, candidates: set[str]) -> set[str]:
    return set(prepared.with_all_before(run_id)) & candidates
