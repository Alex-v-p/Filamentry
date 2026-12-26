"""A plan while it is being made, and the score that ranks it. Seconds and milligrams."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import NamedTuple

from filamentry.planner.engine.calendar import Block, Calendar, to_seconds
from filamentry.planner.engine.material import Allocation, Need, Portion, to_mg_up
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.types import SlotLoad


@dataclass(frozen=True)
class Placement:
    run_id: str
    printer_id: str
    portions: tuple[tuple[int, tuple[Portion, ...]], ...]  # per channel
    slots: tuple[tuple[int, int], ...]  # (spool, slot)
    loads: tuple[SlotLoad, ...]
    loading_start: int
    start: int
    finish: int
    removal: Block
    swap: int = 0  # seconds of swapping right before the loading, only for a first print


@dataclass(frozen=True)
class Undated:
    """A run without times: it waits for a slice nobody has a date or figures for."""

    run_id: str
    printer_id: str
    portions: tuple[tuple[int, tuple[Portion, ...]], ...]


@dataclass(frozen=True)
class Takeoff:
    """Taking the job that is on the bed now off the printer."""

    run_id: str
    printer_id: str
    block: Block


@dataclass(frozen=True)
class Draft:
    placements: tuple[Placement, ...]  # by start
    takeoffs: tuple[Takeoff, ...] = ()
    undated: tuple[Undated, ...] = ()  # after the others, in the order in which they can go


type Details = tuple[int, int, int, int, tuple[int, ...]]


def rank_details(
    *,
    loads: int,
    leftovers: int,
    leftovers_first: bool,
    moved_places: int,
    moved_spools: int,
    order: tuple[int, ...],
) -> Details:
    """What still counts between plans that end at the same moment with as many visits.

    A plan the owner accepted doesn't change only for small leftovers, unless that wish is newer.
    """
    if leftovers_first:
        return (loads, leftovers, moved_places, moved_spools, order)

    return (loads, moved_places, moved_spools, leftovers, order)


class Score(NamedTuple):
    """The ranking below the hard constraints. ``pick`` applies the finish tolerance.

    A wish that is switched off stays 0 here.
    """

    late: int
    nights: int
    finish: int
    visits: int
    loads: int
    leftovers: int
    leftovers_first: bool
    moved_places: int
    moved_spools: int
    order: tuple[int, ...]  # the numbers of the runs, when their order means something

    @property
    def quality(self) -> tuple[int, int]:
        return (self.late, self.nights)

    @property
    def rest(self) -> tuple[int, int, Details]:
        return (self.visits, self.finish, self.details)

    @property
    def details(self) -> Details:
        return rank_details(
            loads=self.loads,
            leftovers=self.leftovers,
            leftovers_first=self.leftovers_first,
            moved_places=self.moved_places,
            moved_spools=self.moved_spools,
            order=self.order,
        )


@dataclass(frozen=True)
class Candidate:
    draft: Draft
    score: Score
    spool_key: tuple[int, ...]  # the stable last tie-breaker


def pick(candidates: Sequence[Candidate], tolerance: int) -> Candidate:
    """The best plan: within the tolerance of the fastest finish, the fewest visits win."""
    quality = min(candidate.score.quality for candidate in candidates)
    good = [candidate for candidate in candidates if candidate.score.quality == quality]
    fastest = min(candidate.score.finish for candidate in good)
    close = [candidate for candidate in good if candidate.score.finish <= fastest + tolerance]

    return min(close, key=lambda c: (c.score.rest, c.spool_key))


def spool_key(needs: Iterable[Need], allocation: Allocation) -> tuple[int, ...]:
    return tuple(portion.spool for need in needs for portion in allocation[need.key])


def estimates_of(portions: Sequence[Portion], estimate_mg: int) -> tuple[int, ...]:
    """What the print should really take from each spool: a next one only when the last is empty."""
    left = estimate_mg
    shares: list[int] = []

    for portion in portions:
        share = min(portion.reserve_mg, left)
        shares.append(share)
        left -= share

    return tuple(shares)


def small_leftovers(prepared: Prepared, needs: Iterable[Need], allocation: Allocation) -> int:
    """Spools with too little left to print with, but not empty, once everything is printed."""
    if not prepared.problem.rules.avoid_leftovers:
        return 0

    left = list(prepared.capacities.left)

    for need in needs:
        portions = allocation[need.key]

        for portion, share in zip(portions, estimates_of(portions, need.estimate_mg), strict=True):
            left[portion.spool] -= share

    limit = to_mg_up(prepared.problem.rules.unusable_below_g)

    return sum(1 for amount in left if 0 < amount < limit)


def moved_spools(prepared: Prepared, allocation: Allocation) -> int:
    """Runs that print from another spool than in the accepted plan."""
    moved = 0

    for accepted in prepared.problem.accepted:
        spools = {
            channel: {prepared.spools[portion.spool].id for portion in portions}
            for (run_id, channel), portions in allocation.items()
            if run_id == accepted.run_id
        }
        before = dict(accepted.spools)
        moved += any(
            before.get(channel) is not None and used != {before[channel]}
            for channel, used in spools.items()
        )

    return moved


def moved_places(prepared: Prepared, draft: Draft) -> int:
    """Runs with times that start at another place than in the accepted plan."""
    accepted = prepared.accepted_places(placement.run_id for placement in draft.placements)

    return sum(
        1
        for place, placement in enumerate(draft.placements, start=1)
        if accepted.get(placement.run_id, place) != place
    )


def score_draft(
    prepared: Prepared, draft: Draft, needs: Iterable[Need], allocation: Allocation
) -> Score:
    loads = sum(len(placement.loads) for placement in draft.placements)
    order = tuple(prepared.by_rank[placement.run_id] for placement in draft.placements)

    return Score(
        late=_seconds_late(prepared, draft),
        nights=night_finishes(prepared, draft),
        finish=last_finish(prepared, draft),
        visits=len(visited_windows(prepared.calendar, draft)),
        loads=loads if prepared.problem.rules.fewer_loads else 0,
        leftovers=small_leftovers(prepared, needs, allocation),
        leftovers_first=prepared.problem.rules.leftovers_first,
        moved_places=moved_places(prepared, draft),
        moved_spools=moved_spools(prepared, allocation),
        order=order if prepared.has_ranks else (),
    )


def last_finish(prepared: Prepared, draft: Draft) -> int:
    ends = [placement.finish for placement in draft.placements]

    if not ends:
        active = prepared.problem.active
        ends = [to_seconds(run.finish_at) for run in active if run.finish_at is not None]

    return max(ends, default=prepared.start)


def visited_windows(calendar: Calendar, draft: Draft) -> set[int]:
    windows = {takeoff.block.window for takeoff in draft.takeoffs}

    for placement in draft.placements:
        windows.add(placement.removal.window)
        window = calendar.window_at(placement.start)

        if window is not None:
            windows.add(window)

    return windows


def night_finishes(prepared: Prepared, draft: Draft) -> int:
    if not prepared.problem.rules.prefer_daytime_finish:
        return 0

    return sum(
        1
        for placement in draft.placements
        if prepared.calendar.sleep_at(placement.finish) is not None
    )


def _seconds_late(prepared: Prepared, draft: Draft) -> int:
    removed = {placement.run_id: placement.removal.end for placement in draft.placements}
    removed |= {takeoff.run_id: takeoff.block.end for takeoff in draft.takeoffs}
    finished = {placement.run_id: placement.finish for placement in draft.placements}
    finished |= {
        run.run_id: to_seconds(run.finish_at)
        for run in prepared.problem.active
        if run.finish_at is not None
    }
    late = 0

    for deadline in prepared.problem.deadlines:
        moments = finished if deadline.at_finish else removed
        ends = [moments[run_id] for run_id in deadline.run_ids if run_id in moments]

        if ends and not deadline.hard:
            late += max(0, max(ends) - to_seconds(deadline.at))

    return late
