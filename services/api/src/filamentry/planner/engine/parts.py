"""Which plates to print, and how often, so that every part gets its copies.

Prefers printing nothing that is not needed, then the least print time. Plates with the same
contents take turns when their times are practically equal. A plate that holds an older version of
a part, or whose contents nobody knows, is not used.
"""

import heapq
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from filamentry.library.contracts import PartKind
from filamentry.planner.engine.types import InvalidProblemError

_MOST_STATES = 50_000

# ASSUMPTION(B14-twins): the four rail plates differ by 3 seconds. Someone who made four plates
# expects to print each of them once, not the quickest one four times.
_SAME_TIME_WITHIN = 0.01


@dataclass(frozen=True)
class PartNeed:
    """Copies still to print of one part revision. Leave out optional parts the owner skips."""

    revision_id: str
    copies: int
    kind: PartKind = PartKind.NEEDED


@dataclass(frozen=True)
class PartCopies:
    revision_id: str
    copies: int


@dataclass(frozen=True)
class PlateOffer:
    plate_id: str
    contents: tuple[PartCopies, ...]
    duration_s: int | None
    contents_known: bool = True
    holds_older_version: bool = False
    older_version_allowed: bool = False


@dataclass(frozen=True)
class PlateRuns:
    plate_id: str
    runs: int


@dataclass(frozen=True)
class SurplusCopies:
    """Copies nobody asked for, and the chosen plates that print them."""

    revision_id: str
    copies: int
    plate_ids: tuple[str, ...]


class UncoveredReason(StrEnum):
    NO_PLATE = "no_plate"
    OLDER_VERSION = "older_version"  # only on plates that also hold an older version
    CONTENTS_NOT_SET = "contents_not_set"  # no known plate has it; ``plate_ids`` might


@dataclass(frozen=True)
class UncoveredNeed:
    revision_id: str
    copies: int
    reason: UncoveredReason
    plate_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class PartPlan:
    runs: tuple[PlateRuns, ...]
    surplus: tuple[SurplusCopies, ...]
    uncovered: tuple[UncoveredNeed, ...]
    # Needed parts that still lack copies. Test and optional parts never keep a project open.
    open_revision_ids: tuple[str, ...]
    exact: bool  # False: valid, but there may be a choice with less surplus or time

    @property
    def keeps_project_open(self) -> bool:
        return bool(self.open_revision_ids)


type _State = tuple[int, ...]  # copies still missing, per coverable need


@dataclass(frozen=True)
class _Plate:
    plate_id: str
    covers: _State
    not_asked_for: int  # copies of parts that nobody needs
    duration_s: int | None


def choose_plates(
    needs: Iterable[PartNeed], plates: Iterable[PlateOffer], *, max_states: int = _MOST_STATES
) -> PartPlan:
    """Runs per plate for the copies that are still needed. The same input gives the same choice."""
    wanted = sorted((need for need in needs if need.copies > 0), key=lambda n: n.revision_id)
    offers = sorted(plates, key=lambda plate: plate.plate_id)
    _check(wanted, offers)

    usable = [offer for offer in offers if _is_usable(offer)]
    printable = {item.revision_id for offer in usable for item in offer.contents if item.copies > 0}
    covered = [need for need in wanted if need.revision_id in printable]

    choices = [_as_plate(offer, covered) for offer in usable]
    choices = [plate for plate in choices if any(plate.covers)]
    chosen, exact = _cover(tuple(need.copies for need in covered), choices, max_states)
    runs = _take_turns(chosen, usable)

    return PartPlan(
        runs=tuple(PlateRuns(plate_id, count) for plate_id, count in runs.items()),
        surplus=_surplus(runs, usable, covered),
        uncovered=tuple(
            _uncovered(need, offers) for need in wanted if need.revision_id not in printable
        ),
        open_revision_ids=tuple(
            need.revision_id for need in wanted if need.kind is PartKind.NEEDED
        ),
        exact=exact,
    )


def _check(needs: list[PartNeed], plates: list[PlateOffer]) -> None:
    if len({need.revision_id for need in needs}) != len(needs):
        raise InvalidProblemError("the same part revision is needed twice")

    if len({plate.plate_id for plate in plates}) != len(plates):
        raise InvalidProblemError("the same plate is given twice")

    if any(item.copies < 0 for plate in plates for item in plate.contents):
        raise InvalidProblemError("a plate cannot hold fewer than zero copies")


def _is_usable(offer: PlateOffer) -> bool:
    return offer.contents_known and (not offer.holds_older_version or offer.older_version_allowed)


def _copies_on(offer: PlateOffer) -> dict[str, int]:
    copies: dict[str, int] = {}

    for item in offer.contents:
        copies[item.revision_id] = copies.get(item.revision_id, 0) + item.copies

    return copies


def _as_plate(offer: PlateOffer, covered: list[PartNeed]) -> _Plate:
    copies = _copies_on(offer)
    covers = tuple(copies.get(need.revision_id, 0) for need in covered)

    return _Plate(offer.plate_id, covers, sum(copies.values()) - sum(covers), offer.duration_s)


# --- Covering all needs --------------------------------------------------------------------------

type _Cost = tuple[int, int, int, int]  # surplus, runs of unknown length, seconds, runs


def _cover(needed: _State, plates: list[_Plate], max_states: int) -> tuple[tuple[str, ...], bool]:
    """Cheapest first over what is still missing. Always continues with the first part that lacks
    copies: in which order the plates are chosen makes no difference."""
    nothing: _Cost = (0, 0, 0, 0)
    queue: list[tuple[_Cost, tuple[str, ...], _State]] = [(nothing, (), needed)]
    settled: set[_State] = set()

    while queue and len(settled) < max_states:
        cost, chosen, missing = heapq.heappop(queue)

        if missing in settled:
            continue

        settled.add(missing)

        if not any(missing):
            return chosen, True

        first = next(index for index, copies in enumerate(missing) if copies)

        for plate in plates:
            if plate.covers[first]:
                following, added = _print(plate, missing)

                if following not in settled:
                    total = _add(cost, added)
                    heapq.heappush(queue, (total, (*chosen, plate.plate_id), following))

    return _cover_greedily(needed, plates), False


def _cover_greedily(needed: _State, plates: list[_Plate]) -> tuple[str, ...]:
    """For large numbers: always the plate with the least surplus and time per useful copy."""
    chosen: list[str] = []
    missing = needed

    while any(missing):
        ranked: list[tuple[float, float, str, _State]] = []

        for plate in plates:
            following, (surplus, unknown, seconds, _) = _print(plate, missing)
            useful = sum(missing) - sum(following)

            if useful:
                time = float("inf") if unknown else seconds / useful
                ranked.append((surplus / useful, time, plate.plate_id, following))

        _, _, plate_id, missing = min(ranked)
        chosen.append(plate_id)

    return tuple(chosen)


def _print(plate: _Plate, missing: _State) -> tuple[_State, _Cost]:
    left = tuple(max(0, m - c) for m, c in zip(missing, plate.covers, strict=True))
    surplus = plate.not_asked_for + sum(plate.covers) - (sum(missing) - sum(left))
    unknown = int(plate.duration_s is None)

    return left, (surplus, unknown, plate.duration_s or 0, 1)


def _add(one: _Cost, other: _Cost) -> _Cost:
    return (one[0] + other[0], one[1] + other[1], one[2] + other[2], one[3] + other[3])


def _take_turns(chosen: tuple[str, ...], offers: list[PlateOffer]) -> dict[str, int]:
    """Runs per plate, with repeats spread over plates that print the same in the same time."""
    contents = {offer.plate_id: frozenset(_copies_on(offer).items()) for offer in offers}
    runs: dict[str, int] = {}

    for plate_id in sorted(set(chosen)):
        original = next(offer for offer in offers if offer.plate_id == plate_id)
        twins = [
            offer
            for offer in offers
            if contents[offer.plate_id] == contents[plate_id] and _takes_as_long(offer, original)
        ]
        twins.sort(key=lambda offer: (offer.duration_s or 0, offer.plate_id))

        for turn in range(chosen.count(plate_id)):
            twin = twins[turn % len(twins)]
            runs[twin.plate_id] = runs.get(twin.plate_id, 0) + 1

    return dict(sorted(runs.items()))


def _takes_as_long(offer: PlateOffer, original: PlateOffer) -> bool:
    if offer.duration_s is None or original.duration_s is None:
        return offer.duration_s == original.duration_s

    return abs(offer.duration_s - original.duration_s) <= original.duration_s * _SAME_TIME_WITHIN


# --- What is left over or not possible -----------------------------------------------------------


def _surplus(
    runs: dict[str, int], offers: list[PlateOffer], covered: list[PartNeed]
) -> tuple[SurplusCopies, ...]:
    asked = {need.revision_id: need.copies for need in covered}
    printed: dict[str, int] = {}
    printed_on: dict[str, list[str]] = {}

    for offer in offers:
        for revision_id, copies in _copies_on(offer).items():
            if offer.plate_id in runs and copies:
                printed[revision_id] = printed.get(revision_id, 0) + copies * runs[offer.plate_id]
                printed_on.setdefault(revision_id, []).append(offer.plate_id)

    return tuple(
        SurplusCopies(revision_id, printed[revision_id] - asked.get(revision_id, 0), tuple(on))
        for revision_id, on in sorted(printed_on.items())
        if printed[revision_id] > asked.get(revision_id, 0)
    )


def _uncovered(need: PartNeed, offers: list[PlateOffer]) -> UncoveredNeed:
    held_back = tuple(
        offer.plate_id
        for offer in offers
        if offer.contents_known and _copies_on(offer).get(need.revision_id)
    )

    if held_back:
        reason = UncoveredReason.OLDER_VERSION
        return UncoveredNeed(need.revision_id, need.copies, reason, held_back)

    unknown = tuple(offer.plate_id for offer in offers if not offer.contents_known)
    reason = UncoveredReason.CONTENTS_NOT_SET if unknown else UncoveredReason.NO_PLATE

    return UncoveredNeed(need.revision_id, need.copies, reason, unknown)
