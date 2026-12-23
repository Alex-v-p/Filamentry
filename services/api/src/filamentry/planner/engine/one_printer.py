"""The best plan on one printer, level by level.

First the fastest finish, then the fewest visits within the tolerance, then the spools. Which
spool a run uses only changes the times when loading takes time; otherwise the first two levels
are solved without looking at spools.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from filamentry.planner.engine.build_timing import build_timing, loaded_spools
from filamentry.planner.engine.drafts import (
    Candidate,
    Draft,
    Placement,
    SlotBoard,
    Takeoff,
    score_draft,
    spool_key,
    unusable_leftover,
)
from filamentry.planner.engine.material import Allocation, AllocationSearch, Portion
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.timeline import TimelineSearch
from filamentry.planner.engine.timing import Aim, Limits, SearchOutcome, Timeline
from filamentry.planner.engine.types import Level, Printer, UnplacedReason

_MOST_ALLOCATIONS = 1_000
# When loading takes time, every division over spools needs its own search for start times.
_MOST_TIMED_ALLOCATIONS = 40
_STEPS_PER_PAIR = 15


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
    key: tuple[int, ...]
    bound: tuple[int, int, tuple[int, ...]]  # loads, unusable leftovers, stable order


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
        self._run_ids = sorted(run_ids)
        self._meter = meter
        self._needs = prepared.needs(self._run_ids)
        self._loading_takes_time = prepared.problem.allowances.loading_s > 0

    def least_late(self) -> tuple[int | None, bool]:
        """Seconds late of the best plan in time (None: none was found), and whether that is
        proven."""
        choices, all_choices = self._spool_choices()
        groups = self._timed_apart(choices)
        found, complete = self._phase(groups, Aim.FASTEST, None, share=1)
        is_proven = complete and (all_choices or not self._loading_takes_time)

        return min((item.timeline.late for item in found), default=None), is_proven

    def solve(self) -> Schedule:
        choices, all_choices = self._spool_choices()

        if not choices:
            return Schedule(None, impossible=all_choices)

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
        found = [
            item
            for item in [*fastest, *fewest]
            if (item.timeline.late, item.timeline.nights) == (late, nights)
            and item.timeline.finish <= first_finish + tolerance
        ]
        chosen = min(found, key=lambda item: (item.timeline.visits, item.timeline.finish))
        fastest_visits = min(
            item.timeline.visits for item in found if item.timeline.finish == first_finish
        )

        limits = Limits(late, nights, chosen.timeline.finish, chosen.timeline.visits)
        best, loads_complete = self._best_spools(choices, chosen, limits)

        proven: set[Level] = set()

        if fastest_complete:
            proven |= {Level.SOFT_DEADLINES, Level.NIGHT_FINISHES, Level.FASTEST_FINISH}

            if visits_complete:
                proven |= {Level.VISITS, Level.FINISH}

                if loads_complete and all_choices:
                    proven |= {Level.SPOOL_LOADS, Level.UNUSABLE_LEFTOVERS}

        return Schedule(
            best,
            fastest_finish=first_finish,
            fastest_visits=fastest_visits,
            proven=frozenset(proven),
        )

    # --- The levels ------------------------------------------------------------------------------

    def _timed_apart(self, choices: Sequence[_SpoolChoice]) -> Sequence[_SpoolChoice | None]:
        """The divisions that need their own times. One None: the times are the same for all."""
        return choices if self._loading_takes_time else [None]

    def _spool_choices(self) -> tuple[list[_SpoolChoice], bool]:
        meter = self._meter.part(self._meter.max_steps // 4)
        search = AllocationSearch(self._needs, self._prepared.capacities, meter)
        loaded = loaded_spools(self._prepared, self._printer)
        most = _MOST_TIMED_ALLOCATIONS if self._loading_takes_time else _MOST_ALLOCATIONS
        choices: list[_SpoolChoice] = []

        for allocation in search.solutions(most):
            key = spool_key(self._needs, allocation)
            waste = unusable_leftover(self._prepared, self._needs, allocation)
            choices.append(_SpoolChoice(allocation, key, (len(set(key) - loaded), waste, key)))

        return sorted(choices, key=lambda choice: choice.bound), search.complete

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
        room = max(1, budget // (_STEPS_PER_PAIR * max(1, len(self._run_ids)) ** 2))

        if len(groups) > room:
            groups = groups[:room]
            complete = False

        for choice in groups:
            meter = self._meter.part(budget // max(1, len(groups)))
            outcome = self._search(choice, aim, limits, meter)
            complete &= outcome.complete
            found += [_Found(timeline, choice) for timeline in outcome.timelines]

        return found, complete

    def _best_spools(
        self, choices: Sequence[_SpoolChoice], chosen: _Found, limits: Limits
    ) -> tuple[Candidate, bool]:
        """Go through the divisions from the most promising one until none can do better."""
        first = chosen.choice or choices[0]
        best = self._candidate(chosen.timeline, first)
        complete = True

        for choice in choices:
            if (best.score.loads, best.score.unusable_mg, best.spool_key) <= choice.bound:
                break

            if self._meter.exhausted:
                complete = False
                break

            if chosen.choice is None:
                candidate = self._candidate(chosen.timeline, choice)
                best = min(best, candidate, key=_rank)

                if candidate.score.loads == choice.bound[0]:
                    continue

            meter = self._meter.part(self._meter.remaining // 3)
            outcome = self._search(choice, Aim.LOADS, limits, meter)
            complete &= outcome.complete

            for timeline in outcome.timelines:
                if (timeline.late, timeline.nights) == (limits.late, limits.nights):
                    best = min(best, self._candidate(timeline, choice), key=_rank)

        return best, complete

    def _search(
        self, choice: _SpoolChoice | None, aim: Aim, limits: Limits | None, meter: Meter
    ) -> SearchOutcome:
        allocation = choice.allocation if choice else None
        timing = build_timing(self._prepared, self._printer, self._run_ids, self._needs, allocation)

        return TimelineSearch(timing, aim, meter, limits).run()

    # --- From order and times to a draft ---------------------------------------------------------

    def _candidate(self, timeline: Timeline, choice: _SpoolChoice) -> Candidate:
        draft = self._draft(timeline, choice.allocation)
        score = score_draft(self._prepared, draft, self._needs, choice.allocation)

        return Candidate(draft, score, choice.key)

    def _draft(self, timeline: Timeline, allocation: Allocation) -> Draft:
        spools = self._prepared.spools
        board = SlotBoard(self._printer)
        steps = timeline.steps
        portions = [_portions(allocation, step.job.run_id) for step in steps if step.job]
        used = [[spools[index].id for index in _spools_of(item)] for item in portions]
        placements: list[Placement] = []

        for position, step in enumerate(steps):
            if step.job is None:
                continue

            next_use = {
                spool_id: later
                for later in range(len(steps) - 1, position, -1)
                for spool_id in used[later]
            }
            keep = frozenset(spools[index].id for index in step.loaded)
            loads = board.load(used[position], keep, next_use)
            lead = len(loads) * self._prepared.problem.allowances.loading_s
            is_last = position == len(steps) - 1
            removal = timeline.last_removal if is_last else steps[position + 1].removal

            if removal is None:
                raise RuntimeError("every print is taken off before the next one")

            placements.append(
                Placement(
                    run_id=step.job.run_id,
                    printer_id=self._printer.id,
                    portions=portions[position],
                    slots=tuple(
                        (index, board.slot_of(spools[index].id))
                        for index in _spools_of(portions[position])
                    ),
                    loads=loads,
                    loading_start=step.start - lead,
                    start=step.start,
                    finish=step.finish,
                    removal=removal,
                )
            )

        active = self._prepared.active_on(self._printer.id)

        if active is None:
            return Draft(tuple(placements))

        block = steps[0].removal if steps else timeline.last_removal

        if block is None:
            raise RuntimeError("the running print is taken off first")

        return Draft(tuple(placements), (Takeoff(active.run_id, self._printer.id, block),))


def _portions(allocation: Allocation, run_id: str) -> tuple[tuple[int, tuple[Portion, ...]], ...]:
    return tuple(
        (channel, portions) for (owner, channel), portions in allocation.items() if owner == run_id
    )


def _spools_of(portions: tuple[tuple[int, tuple[Portion, ...]], ...]) -> list[int]:
    return sorted({portion.spool for _, items in portions for portion in items})


def _rank(
    candidate: Candidate,
) -> tuple[tuple[int, int], tuple[int, int, int, int], tuple[int, ...]]:
    return (candidate.score.quality, candidate.score.rest, candidate.spool_key)
