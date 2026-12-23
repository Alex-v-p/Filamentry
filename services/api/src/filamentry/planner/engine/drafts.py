"""A plan while it is being made, and the score that ranks it. Seconds and milligrams."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import NamedTuple

from filamentry.planner.engine.calendar import Block, Calendar, to_seconds
from filamentry.planner.engine.material import Allocation, Need, Portion, to_mg_up
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.types import Printer, SlotLoad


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


class Score(NamedTuple):
    """The ranking below the hard constraints. ``pick`` applies the finish tolerance."""

    late: int
    nights: int
    finish: int
    visits: int
    loads: int
    unusable_mg: int

    @property
    def quality(self) -> tuple[int, int]:
        return (self.late, self.nights)

    @property
    def rest(self) -> tuple[int, int, int, int]:
        return (self.visits, self.finish, self.loads, self.unusable_mg)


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


def unusable_leftover(prepared: Prepared, needs: Iterable[Need], allocation: Allocation) -> int:
    """Remainders too small to print with, over all spools, once everything is printed."""
    left = list(prepared.capacities)

    for need in needs:
        portions = allocation[need.key]

        for portion, share in zip(portions, estimates_of(portions, need.estimate_mg), strict=True):
            left[portion.spool] -= share

    limit = to_mg_up(prepared.problem.rules.unusable_below_g)

    return sum(amount for amount in left if 0 < amount < limit)


def score_draft(
    prepared: Prepared, draft: Draft, needs: Iterable[Need], allocation: Allocation
) -> Score:
    return Score(
        late=_seconds_late(prepared, draft),
        nights=night_finishes(prepared, draft),
        finish=last_finish(prepared, draft),
        visits=len(visited_windows(prepared.calendar, draft)),
        loads=sum(len(placement.loads) for placement in draft.placements),
        unusable_mg=unusable_leftover(prepared, needs, allocation),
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
    late = 0

    for deadline in prepared.problem.deadlines:
        ends = [removed[run_id] for run_id in deadline.run_ids if run_id in removed]

        if ends and not deadline.hard:
            late += max(0, max(ends) - to_seconds(deadline.at))

    return late


class SlotBoard:
    """What is in the slots of one printer, and which spool makes room for the next."""

    def __init__(self, printer: Printer) -> None:
        self.count = printer.channel_count
        self.content = {
            item.slot: item.spool_id
            for item in printer.loaded
            if item.slot <= printer.channel_count
        }

    def missing(self, spool_ids: Iterable[str]) -> list[str]:
        present = set(self.content.values())

        return [spool_id for spool_id in spool_ids if spool_id not in present]

    def take_out(self, spool_id: str) -> None:
        self.content = {slot: held for slot, held in self.content.items() if held != spool_id}

    def load(
        self, spool_ids: Sequence[str], keep: frozenset[str], next_use: dict[str, int]
    ) -> tuple[SlotLoad, ...]:
        """Empty slots first, then the spool that is needed again last or never."""
        loads: list[SlotLoad] = []

        for spool_id in self.missing(spool_ids):
            slot = self._free_slot(spool_ids, keep, next_use)
            loads.append(SlotLoad(slot, spool_id, self.content.get(slot)))
            self.content[slot] = spool_id

        return tuple(loads)

    def slot_of(self, spool_id: str) -> int:
        return next(slot for slot in sorted(self.content) if self.content[slot] == spool_id)

    def _free_slot(
        self, needed_now: Sequence[str], keep: frozenset[str], next_use: dict[str, int]
    ) -> int:
        never = len(next_use) + 1_000_000

        def rank(slot: int) -> tuple[bool, bool, int, int]:
            held = self.content.get(slot)

            if held is None:
                return (False, False, -never - 1, slot)

            return (held in needed_now, held in keep, -next_use.get(held, never), slot)

        return min(range(1, self.count + 1), key=rank)
