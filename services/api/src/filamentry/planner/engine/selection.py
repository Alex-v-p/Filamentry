"""The runs that go on to the search, and how to leave out as few as possible."""

from collections.abc import Callable, Collection
from dataclasses import dataclass, field, replace

from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.types import Blocker, BlockerKind, Unplaced, UnplacedReason

# A must rule of the owner about when things happen. Too little filament, or a printer that can't
# print the plate, only keeps that plate out.
_ABOUT_TIME = {
    BlockerKind.OPERATOR_WINDOWS,
    BlockerKind.NO_OVERNIGHT_RUNNING,
    BlockerKind.START_PIN,
    BlockerKind.PLACE_PIN,
    BlockerKind.HARD_DEADLINE,
}

type _Fits = Callable[[set[str]], bool]


@dataclass
class Selection:
    """The runs that go on to the search, and why the others do not."""

    run_ids: set[str]
    unplaced: dict[str, Unplaced] = field(default_factory=dict)
    blockers: list[Blocker] = field(default_factory=list)
    # No other choice plans more needed runs with the filament there is.
    most_is_proven: bool = True

    def leave_out(self, prepared: Prepared, unplaced: Unplaced) -> None:
        """Without this run everything that waits for it has to stay out too."""
        self.unplaced[unplaced.run_id] = unplaced
        self.run_ids.discard(unplaced.run_id)

        out = prepared.with_dependents(self.unplaced)

        for run_id in sorted(out - set(self.unplaced)):
            waits_for = tuple(sorted(prepared.waits_for[run_id] & out))
            self.unplaced[run_id] = Unplaced(
                run_id, UnplacedReason.WAITS_FOR_UNPLACED, waits_for=waits_for
            )
            self.run_ids.discard(run_id)

    def take_back(self, run_ids: Collection[str]) -> None:
        """These runs can be planned after all."""
        self.blockers = [item for item in self.blockers if not set(item.run_ids) & set(run_ids)]

        for run_id in run_ids:
            self.unplaced.pop(run_id, None)

    def block(self, prepared: Prepared, blocker: Blocker) -> None:
        stops_a_needed_run = not blocker.run_ids or bool(set(blocker.run_ids) & prepared.needed)
        blocks_everything = blocker.kind in _ABOUT_TIME and stops_a_needed_run
        self.blockers.append(replace(blocker, blocks_everything=blocks_everything))

        for run_id in blocker.run_ids:
            if run_id in self.run_ids:
                self.leave_out(prepared, Unplaced(run_id, UnplacedReason.BLOCKED))


def least_to_leave_out(
    prepared: Prepared,
    members: set[str],
    *,
    fits: _Fits,
    size: Callable[[str], int],
    short: Callable[[str, set[str]], int],
) -> list[str]:
    """One run if that is enough, otherwise what is left after adding the runs one by one.

    Between equals the highest rank goes, then the one that lacks least by ``short``.
    """
    enough: list[tuple[tuple[int, int, int, int, int, str], str]] = []

    for run_id in sorted(members):
        dropped = prepared.with_dependents([run_id]) & members
        rest = members - dropped

        if fits(rest):
            cost = (
                _needed(prepared, dropped),
                len(dropped),
                -prepared.runs[run_id].rank,
                short(run_id, rest),
                size(run_id),
                run_id,
            )
            enough.append((cost, run_id))

    best_alone = min(enough, default=None)

    if best_alone is not None and best_alone[0][0] == 0:
        return [best_alone[1]]

    one_by_one = _add_one_by_one(prepared, members, fits, size)
    dropped = prepared.with_dependents(one_by_one) & members

    # Two optional plates are easier to miss than one that the project needs.
    if best_alone is None or _needed(prepared, dropped) < best_alone[0][0]:
        return one_by_one

    return [best_alone[1]]


def _needed(prepared: Prepared, run_ids: frozenset[str]) -> int:
    return len(run_ids & prepared.needed)


def _add_one_by_one(
    prepared: Prepared, members: set[str], fits: _Fits, size: Callable[[str], int]
) -> list[str]:
    """What is left over when the runs are added in order as long as they fit."""
    kept: set[str] = set()
    left_out: list[str] = []

    for run_id in _easiest_first(prepared, members, size):
        if prepared.waits_for[run_id] & members - kept:
            continue

        if fits(kept | {run_id}):
            kept.add(run_id)
        else:
            left_out.append(run_id)

    return left_out


def _easiest_first(prepared: Prepared, members: set[str], size: Callable[[str], int]) -> list[str]:
    """Needed runs first, then low ranks, then small ones, but never before what they wait for."""
    ordered: list[str] = []
    left = set(members)

    while left:
        free = [run_id for run_id in left if not prepared.waits_for[run_id] & left]
        following = min(
            free,
            key=lambda r: (r not in prepared.needed, prepared.runs[r].rank, size(r), r),
        )
        ordered.append(following)
        left.remove(following)

    return ordered
