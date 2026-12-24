"""Rules about what a plate needs: "Filament needed", "Estimate" and "Least filament first".

They are about the need and never about the stock, so a running print changes none of them.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from filamentry.library.contracts import UNKNOWN
from filamentry.library.saved_filters import EstimateChoice, SavedFilters
from filamentry.planner.contracts import (
    FilamentNeed,
    GramsSource,
    ModelNeeds,
    PlateNeed,
    PlateRef,
)

_FROM_ESTIMATE = {
    GramsSource.SLICER: EstimateChoice.SLICER,
    GramsSource.ENTERED: EstimateChoice.ENTERED,
}


@dataclass(frozen=True)
class PlateGrams:
    """What one plate takes of the chosen filament."""

    plate: PlateNeed
    filaments: tuple[FilamentNeed, ...]
    grams: Decimal | None  # None: unknown, or amounts that may not be added up


@dataclass(frozen=True)
class NeededTotal:
    """What the needed plates take together. ``known_g`` None: nothing is known."""

    known_g: Decimal | None
    unknown_plates: tuple[PlateRef, ...]
    pieces_not_counted: int  # pieces of needed parts that no plate holds
    is_complete: bool


# --- One filament of a plate ----------------------------------------------------------------------


def _is_chosen(value: str | None, chosen: Sequence[str]) -> bool:
    """Compared by name, without capitals. "Unknown" is a choice of its own."""
    return not chosen or (value or UNKNOWN).casefold() in {one.casefold() for one in chosen}


def plates_with(needs: ModelNeeds, view: SavedFilters) -> list[PlateGrams]:
    """The plates that use the chosen material and colour, both of the same filament."""
    found = []

    for plate in needs.plates:
        filaments = tuple(
            one
            for one in plate.filaments
            if _is_chosen(one.material, view.materials)
            and _is_chosen(one.colour_name, view.colours)
        )

        if filaments:
            found.append(PlateGrams(plate, filaments, _sum(plate, filaments)))

    return found


def _sum(plate: PlateNeed, filaments: Sequence[FilamentNeed]) -> Decimal | None:
    """Colours of a plain .gcode are never added up: the waste between them is missing."""
    if plate.waste_missing and len(filaments) > 1:
        return None

    grams = [one.grams for one in filaments if one.grams is not None]

    return sum(grams, Decimal(0)) if len(grams) == len(filaments) else None


def matching_plates(needs: ModelNeeds, view: SavedFilters) -> list[PlateGrams]:
    """The plates under the limit, the one that needs the least first."""
    limit = view.max_grams
    matching = [
        (one.grams, one)
        for one in plates_with(needs, view)
        # Less than the number: 50.00 g isn't under 50 g.
        if one.grams is not None and limit is not None and one.grams < limit
    ]

    return [one for _, one in sorted(matching, key=lambda pair: pair[0])]


def unknown_plates(needs: ModelNeeds, view: SavedFilters) -> list[PlateGrams]:
    """Plates of the chosen filament of which nobody knows how much they take."""
    return [one for one in plates_with(needs, view) if one.grams is None]


def without_material(needs: ModelNeeds, view: SavedFilters) -> list[PlateGrams]:
    """Plates that would match, if the file said which material it is."""
    if not view.materials or UNKNOWN in view.materials:
        return []

    any_material = view.model_copy(update={"materials": (UNKNOWN,)})

    return matching_plates(needs, any_material)


# --- The whole model ------------------------------------------------------------------------------


def total_needed(needs: ModelNeeds) -> NeededTotal:
    """For one model, so a plate that it takes three times counts three times."""
    plates = needs.needed_plates
    known = [plate.total_g * plate.times for plate in plates if plate.total_g is not None]
    unknown = [plate for plate in plates if plate.total_g is None]

    return NeededTotal(
        known_g=sum(known, Decimal(0)) if known else None,
        unknown_plates=tuple(plate.plate for plate in unknown if plate.plate is not None),
        pieces_not_counted=needs.pieces_not_counted,
        is_complete=bool(known) and not unknown and not needs.parts_without_plate,
    )


def estimate_choices_of(needs: ModelNeeds) -> set[EstimateChoice]:
    """Every choice that is true for at least one needed plate.

    An old or unconfirmed estimate of the slicer is still from the slicer. The grams of a last
    print are no estimate.
    """
    found = {
        _FROM_ESTIMATE.get(plate.source, EstimateChoice.NONE)
        if plate.source is not None
        else EstimateChoice.NONE
        for plate in needs.needed_plates
    }

    if not needs.needed_plates or needs.parts_without_plate:
        found.add(EstimateChoice.NONE)

    return found
