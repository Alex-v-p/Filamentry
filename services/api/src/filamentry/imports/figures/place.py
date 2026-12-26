"""Where a set of figures stands on its plate: in use, beside, or in the history.

The state is worked out, the place is stored, because it depends on the order of events. These are
the 8 rules of "Place: in use, beside, history" in docs/design/D3.md.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum

from filamentry.imports.figures.compare import compare
from filamentry.imports.figures.facts import FigureSet, Origin
from filamentry.imports.figures.state import State

_SAME_GRAMS = Decimal("0.005")
_SAME_SECONDS = 1


class Place(StrEnum):
    IN_USE = "in_use"
    BESIDE = "beside"  # never in use
    HISTORY = "history"  # was in use, and made way


@dataclass(frozen=True)
class Placed:
    """A set with what decides its place among the others for the same filament."""

    figures: FigureSet
    state: State
    place: Place
    # The number of the event with which the owner chose or confirmed it. 0: never.
    chosen: int = 0
    # Given to a revision that isn't in use: "For revision 2".
    waits_for_revision: bool = False


def settle(sets: Sequence[Placed], *, takes_over: str | None = None) -> dict[str, Place]:
    """The place of each set of one plate and filament, after an event.

    ``takes_over``: the set that the owner just added, confirmed or chose. It only comes into use
    when it is current.
    """
    # Two of them when the plate itself got the filament that one of them was chosen for.
    were_in_use = [one for one in sets if one.place is Place.IN_USE]
    in_use = max(were_in_use, key=_claim, default=None)
    wanted = next((one for one in sets if one.figures.id == takes_over), None)
    candidates = [one for one in sets if one is not in_use and not one.waits_for_revision]

    if wanted is not None and wanted.state is State.CURRENT and not wanted.waits_for_revision:
        winner: Placed | None = wanted
    else:
        winner = _after_event(in_use, candidates)

    places = {one.figures.id: one.place for one in sets}
    places |= {one.figures.id: Place.HISTORY for one in were_in_use}

    if winner is not None:
        places[winner.figures.id] = Place.IN_USE

    return places


def _claim(one: Placed) -> tuple[bool, tuple[int, int, int]]:
    return one.state is State.CURRENT, _strength(one)


def _after_event(in_use: Placed | None, candidates: Sequence[Placed]) -> Placed | None:
    current = [one for one in candidates if one.state is State.CURRENT]

    if in_use is not None and in_use.state is State.CURRENT:
        # The last good print only counts while nothing else does.
        if in_use.figures.origin is Origin.LAST_PRINT and not in_use.chosen:
            current = [one for one in current if one.figures.origin is not Origin.LAST_PRINT]
        else:
            current = []

        if not current:
            return in_use

    if current:
        return max(current, key=_strength)

    # Nothing is current. The ones in use keep their place; only figures that wait for a
    # confirmation go before old ones and ones that couldn't be compared.
    waiting = [one for one in candidates if one.state is State.NOT_CONFIRMED]

    if in_use is not None:
        gives_way = in_use.state in (State.OLD, State.COULDNT_COMPARE)

        return max(waiting, key=_age) if gives_way and waiting else in_use

    complete = [one for one in candidates if one.state is not State.INCOMPLETE]

    return max(waiting or complete or candidates, key=_age, default=None)


def _strength(one: Placed) -> tuple[int, int, int]:
    """The ones the owner chose, else the newest from a slicer, else typed, else a last print."""
    kinds = {Origin.TYPED: 1, Origin.LAST_PRINT: 0}
    kind = kinds.get(one.figures.origin, 2)

    return one.chosen, kind, one.figures.number


def _age(one: Placed) -> int:
    return one.figures.number


# --- Adding figures -------------------------------------------------------------------------------


def is_same_set(first: FigureSet, second: FigureSet) -> bool:
    """Nr. 7: the same grams, time and compared values, so the file joins the first set."""
    if first.for_filaments != second.for_filaments or first.holds_shape != second.holds_shape:
        return False

    if first.duration_s is None or second.duration_s is None:
        return False

    if abs(first.duration_s - second.duration_s) > _SAME_SECONDS or not _same_grams(first, second):
        return False

    return compare(
        replace(first.made_for, has_project=True, content=None),
        replace(second.made_for, has_project=True, content=None),
        holds_shape=first.holds_shape,
        are_two_files=(
            first.origin.is_slicer
            and second.origin.is_slicer
            and first.made_for.content != second.made_for.content
        ),
    ).is_same


def _same_grams(first: FigureSet, second: FigureSet) -> bool:
    if not first.is_complete or not second.is_complete:
        return False

    grams_first = _per_filament(first)
    grams_second = _per_filament(second)

    return len(grams_first) == len(grams_second) and all(
        names == other_names and abs(grams - other) <= _SAME_GRAMS
        for (names, grams), (other_names, other) in zip(grams_first, grams_second, strict=True)
    )


def _per_filament(figures: FigureSet) -> list[tuple[tuple[str, str], Decimal]]:
    lines = [
        (((one.material or "").casefold(), (one.colour or "").casefold()), one.grams or Decimal(0))
        for one in figures.lines
        if not one.not_used
    ]

    return sorted(lines) if lines else [(("", ""), figures.total_grams or Decimal(0))]


class ChoiceReason(StrEnum):
    """Why the owner is asked which estimate counts."""

    TYPED_THERE = "typed_there"  # figures entered by the owner are there and current
    BETTER_THERE = "better_there"  # a .gcode with several filaments leaves out the waste
    ANOTHER_SLICE_THERE = "another_slice_there"  # no project, and both fit what is known


def must_ask(there: FigureSet, new: FigureSet, *, has_project: bool) -> ChoiceReason | None:
    """Both are current. None: the new ones count, and nothing is asked."""
    if new.origin is Origin.TYPED:
        return None

    if there.origin is Origin.TYPED:
        return ChoiceReason.TYPED_THERE

    has_waste = there.origin in (Origin.SLICED_3MF, Origin.PROJECT_3MF)

    if has_waste and new.misses_waste:
        return ChoiceReason.BETTER_THERE

    is_another_slice = (
        not has_project
        and new.origin is Origin.SLICED_3MF
        and new.holds_shape
        and bool(compare(there.made_for, new.made_for).differences)
    )

    return ChoiceReason.ANOTHER_SLICE_THERE if is_another_slice else None
