"""The best plan on one printer, level by level.

First the fastest finish, then the fewest visits within the tolerance, then the details: spools
to load, the accepted plan, small leftovers and the plate numbers (``drafts.rank_details``). Which
spool a run uses only changes the times when loading takes time; otherwise the first two levels are
solved without looking at spools.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from filamentry.planner.engine.build_timing import (
    build_timing,
    in_accepted_order,
    loaded_spools,
)
from filamentry.planner.engine.draft_builder import build_draft, undated_runs_of
from filamentry.planner.engine.drafts import (
    Candidate,
    Details,
    Draft,
    moved_spools,
    pick,
    rank_details,
    score_draft,
    small_leftovers,
    spool_key,
)
from filamentry.planner.engine.material import Allocation
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.spool_divisions import spool_divisions
from filamentry.planner.engine.timeline import TimelineSearch
from filamentry.planner.engine.timing import Aim, Limits, SearchOutcome, Timeline, Timing
from filamentry.planner.engine.types import Level, Printer, UnplacedReason

_MOST_ALLOCATIONS = 1_000
# When loading takes time, every division over spools needs its own search for start times.
_MOST_TIMED_ALLOCATIONS = 40
_STEPS_PER_PAIR = 15
_NEVER = 1 << 62

_DETAILS = {
    Level.SPOOL_LOADS,
    Level.MOVED_PLACES,
    Level.MOVED_SPOOLS,
    Level.UNUSABLE_LEFTOVERS,
}


type _Rank = tuple[Details, tuple[int, ...]]


@dataclass(frozen=True)
class Schedule:
    """``best`` None with ``impossible`` False: ``why_none`` says why that is no proof."""

    best: Candidate | None
    impossible: bool = False
    why_none: UnplacedReason = UnplacedReason.OUT_OF_TIME
    fastest_finish: int | None = None
    fastest_visits: int | None = None
    proven: frozenset[Level] = frozenset()


@dataclass(frozen=True)
class _SpoolChoice:
    """One division over spools. ``bound``: no order of the runs does better with it."""

    allocation: Allocation
    key: tuple[int, ...]  # the stable last tie-breaker
    loads: int
    leftovers: int
    leftovers_first: bool
    moved: int

    def bound(self, order: Timeline | None) -> _Rank:
        """``order`` is the best order of the runs when nobody looks at spools."""
        details = rank_details(
            loads=self.loads,
            leftovers=self.leftovers,
            leftovers_first=self.leftovers_first,
            moved_places=0 if order is None else order.moved,
            moved_spools=self.moved,
            order=() if order is None else order.order,
        )

        return (details, self.key)


@dataclass(frozen=True)
class _Found:
    timeline: Timeline
    choice: _SpoolChoice | None  # None: the times hold for every choice


class OnePrinter:
    def __init__(
        self, prepared: Prepared, printer: Printer, run_ids: Iterable[str], meter: Meter
    ) -> None:
        self._prepared = prepared
        self._printer = printer
        self._run_ids = sorted(run_ids, key=lambda run_id: prepared.by_rank[run_id])
        self._dated = [run_id for run_id in self._run_ids if run_id not in prepared.undated]
        self._has_accepted_places = bool(prepared.accepted_places(self._dated))
        self._meter = meter
        self._needs = prepared.needs(self._run_ids)
        self._loading_takes_time = prepared.problem.allowances.loading_s > 0

    def least_late(self) -> tuple[int | None, bool]:
        """Seconds late of the best plan in time (None: none was found), and whether that is
        proven."""
        if self._has_nothing_to_time():
            return 0, True

        choices, all_choices = self._spool_choices()
        groups = self._timed_apart(choices)
        found, complete = self._phase(groups, Aim.FASTEST, None, share=1)
        is_proven = complete and (all_choices or not self._loading_takes_time)

        return min((item.timeline.late for item in found), default=None), is_proven

    def solve(self) -> Schedule:
        choices, all_choices = self._spool_choices()

        if not choices:
            return Schedule(None, impossible=all_choices)

        if self._has_nothing_to_time():
            return self._without_times(choices, all_choices)

        groups = self._timed_apart(choices)
        fastest, fastest_complete = self._phase(groups, Aim.FASTEST, None, share=3)
        fastest_complete &= all_choices or not self._loading_takes_time

        if not fastest:
            return Schedule(None, impossible=fastest_complete)

        late, nights, first_finish = min(
            (f.timeline.late, f.timeline.nights, f.timeline.finish) for f in fastest
        )
        tolerance = self._prepared.problem.rules.finish_tolerance_s
        limits = Limits(late, nights, first_finish + tolerance)

        fewest, visits_complete = self._phase(groups, Aim.VISITS, limits, share=2)
        found = [*fastest, *fewest]
        # A later pass may beat any earlier level when a search was cut short.
        fastest_times = min(
            (item.timeline.late, item.timeline.nights, item.timeline.finish, item.timeline.visits)
            for item in found
        )
        late, nights, first_finish, _ = fastest_times
        close = [
            item
            for item in found
            if (item.timeline.late, item.timeline.nights) == (late, nights)
            and item.timeline.finish <= first_finish + tolerance
        ]
        chosen = min(
            close,
            key=lambda item: (item.timeline.visits, item.timeline.finish, item.timeline.moved),
        )

        limits = Limits(late, nights, chosen.timeline.finish, chosen.timeline.visits)
        candidates, details_complete = self._best_details(choices, chosen, limits)
        # The details pass can improve earlier levels too. Its limits already
        # require at most the chosen visits and finish, so retain every improvement.
        best = pick(candidates, tolerance)
        details_times = min(
            (c.score.late, c.score.nights, c.score.finish, c.score.visits) for c in candidates
        )
        _, _, first_finish, fastest_visits = min(fastest_times, details_times)

        proven: set[Level] = set()

        if fastest_complete:
            proven |= {Level.SOFT_DEADLINES, Level.NIGHT_FINISHES, Level.FASTEST_FINISH}

            if visits_complete:
                proven |= {Level.VISITS, Level.FINISH}

                if details_complete and all_choices:
                    proven |= _DETAILS

        return Schedule(
            best,
            fastest_finish=first_finish,
            fastest_visits=fastest_visits,
            proven=frozenset(proven),
        )

    def _has_nothing_to_time(self) -> bool:
        return not self._dated and self._prepared.active_on(self._printer.id) is None

    def _without_times(self, choices: Sequence[_SpoolChoice], all_choices: bool) -> Schedule:
        """Every run waits for a slice. Only the division over spools is left to choose."""
        choice = choices[0]
        draft = Draft((), undated=undated_runs_of(self._prepared, self._run_ids, choice.allocation))
        score = score_draft(self._prepared, draft, self._needs, choice.allocation)
        proven = frozenset(Level) if all_choices else frozenset[Level]()

        return Schedule(Candidate(draft, score, choice.key), proven=proven)

    # --- The levels ------------------------------------------------------------------------------

    def _timed_apart(self, choices: Sequence[_SpoolChoice]) -> Sequence[_SpoolChoice | None]:
        """The divisions that need their own times. One None: the times are the same for all."""
        return choices if self._loading_takes_time else [None]

    def _spool_choices(self) -> tuple[list[_SpoolChoice], bool]:
        meter = self._meter.part(self._meter.max_steps // 4)
        most = _MOST_TIMED_ALLOCATIONS if self._loading_takes_time else _MOST_ALLOCATIONS
        allocations, complete = spool_divisions(self._prepared, self._needs, most, meter)
        loaded = loaded_spools(self._prepared, self._printer)
        rules = self._prepared.problem.rules
        choices: list[_SpoolChoice] = []

        for allocation in allocations:
            key = spool_key(self._needs, allocation)
            dated = {
                portion.spool
                for need in self._needs
                if need.run_id not in self._prepared.undated
                for portion in allocation[need.key]
            }
            choices.append(
                _SpoolChoice(
                    allocation,
                    key,
                    loads=len(dated - loaded) if rules.fewer_loads else 0,
                    leftovers=small_leftovers(self._prepared, self._needs, allocation),
                    leftovers_first=rules.leftovers_first,
                    moved=moved_spools(self._prepared, allocation),
                )
            )

        return sorted(choices, key=lambda choice: choice.bound(None)), complete

    def _phase(
        self,
        groups: Sequence[_SpoolChoice | None],
        aim: Aim,
        limits: Limits | None,
        *,
        share: int,
    ) -> tuple[list[_Found], bool]:
        found: list[_Found] = []
        complete = True
        budget = self._meter.remaining // share

        # A search needs some room per run and per pair of runs. Better a few good searches than
        # many hopeless ones; the divisions come with the most promising first.
        room = max(1, budget // (_STEPS_PER_PAIR * max(1, len(self._dated)) ** 2))

        if len(groups) > room:
            groups = groups[:room]
            complete = False

        for choice in groups:
            meter = self._meter.part(budget // max(1, len(groups)))
            outcome = self._search(choice, aim, limits, meter)
            complete &= outcome.complete
            found += [_Found(timeline, choice) for timeline in outcome.timelines]

        return found, complete

    def _best_details(
        self, choices: Sequence[_SpoolChoice], chosen: _Found, limits: Limits
    ) -> tuple[list[Candidate], bool]:
        """Retain completed orders, also when a later pass beats the time limits."""
        first = chosen.choice or choices[0]
        order = chosen.timeline
        best = self._candidate(order, first)
        candidates = [best]
        complete = True
        best_order = None

        if not self._loading_takes_time:
            best_order = order
            if self._has_accepted_places or self._prepared.has_ranks:
                meter = self._meter.part(self._meter.remaining // 2)
                outcome = self._search(None, Aim.DETAILS, limits, meter)
                complete = outcome.complete
                orders = [order, *outcome.timelines]
                candidates.extend(self._candidate(item, first) for item in outcome.timelines)
                best = pick(candidates, self._prepared.problem.rules.finish_tolerance_s)
                order = orders[candidates.index(best)]

                # Only a complete search gives a lower bound for other spool choices.
                best_order = None
                if complete:
                    best_order = min(
                        outcome.timelines, key=lambda item: (item.moved, item.order), default=order
                    )

            if not self._prepared.problem.rules.fewer_loads:
                return candidates, complete

        # A spool bound can end the search for better details, but can never
        # discard an earlier finish or a better deadline already found.
        best_on_order = best
        for choice in choices:
            if _rank(best) <= choice.bound(best_order):
                break

            if self._meter.exhausted:
                complete = False
                break

            if chosen.choice is None:
                candidate = best if choice is first else self._candidate(order, choice)
                best_on_order = min(best_on_order, candidate, key=_rank)
                best = min(best, candidate, key=_rank)

                if _rank(candidate) <= choice.bound(best_order):
                    continue

            meter = self._meter.part(self._meter.remaining // 3)
            outcome = self._search(choice, Aim.DETAILS, limits, meter)
            complete &= outcome.complete

            for timeline in outcome.timelines:
                candidate = self._candidate(timeline, choice)
                candidates.append(candidate)
                if candidate.score.quality == (limits.late, limits.nights):
                    best = min(best, candidate, key=_rank)

        if best_on_order is not candidates[0]:
            candidates.append(best_on_order)
        return candidates, complete

    def _search(
        self, choice: _SpoolChoice | None, aim: Aim, limits: Limits | None, meter: Meter
    ) -> SearchOutcome:
        allocation = choice.allocation if choice else None
        timing = build_timing(self._prepared, self._printer, self._dated, self._needs, allocation)
        if not self._has_accepted_places:
            return _search_timeline(timing, aim, limits, meter)

        # Keep the accepted order in hand before unrestricted improvement can
        # use the clock. New plates can still be inserted, so bound this pass too.
        budget = meter.part(min(meter.remaining // 4, len(timing.jobs) ** 2 + 1))
        kept = TimelineSearch(in_accepted_order(timing), aim, budget, limits).run()
        outcome = _search_timeline(timing, aim, limits, meter)

        if outcome.complete:
            return outcome

        return SearchOutcome((*outcome.timelines, *kept.timelines), complete=False)

    def _candidate(self, timeline: Timeline, choice: _SpoolChoice) -> Candidate:
        draft = build_draft(
            self._prepared, self._printer, self._run_ids, timeline, choice.allocation
        )
        score = score_draft(self._prepared, draft, self._needs, choice.allocation)

        return Candidate(draft, score, choice.key)


def _search_timeline(
    timing: Timing, aim: Aim, limits: Limits | None, meter: Meter
) -> SearchOutcome:
    has_a_first_project = any(job.goes_first for job in timing.jobs)

    if aim is not Aim.FASTEST or not has_a_first_project:
        return TimelineSearch(timing, aim, meter, limits).run()

    # First every run as early as it can. Then with waiting, to see whether that beats it.
    quick = TimelineSearch(timing, aim, meter.part(meter.remaining // 3), limits).run()
    found = [(item.late, item.nights, item.finish) for item in quick.timelines]
    to_beat = min(found, default=(_NEVER, 0, 0))
    thorough = TimelineSearch(timing, aim, meter, limits, to_beat).run()

    return SearchOutcome((*quick.timelines, *thorough.timelines), thorough.complete)


def _rank(candidate: Candidate) -> _Rank:
    return (candidate.score.details, candidate.spool_key)
