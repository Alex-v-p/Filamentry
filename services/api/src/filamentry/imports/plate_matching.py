"""Which plate of a model the figures of a file without a shape are for (B9, B32.22, B76).

A ``.gcode`` doesn't name its plate, so a guess is only made when exactly one plate fits.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from filamentry.core.colours import colour_name
from filamentry.imports import gcode_names
from filamentry.imports.contracts import PlateRequirement
from filamentry.imports.known_models import KnownModel
from filamentry.imports.parsing.types import ParsedFile, ParsedPlate
from filamentry.imports.values import normalised_name, plate_key

GRAMS_TOLERANCE = Decimal("0.05")
SECONDS_TOLERANCE = 60


@dataclass(frozen=True)
class PlateFit:
    plate: PlateRequirement
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class FittingPlates:
    plates: tuple[PlateFit, ...]
    only: UUID | None  # the one plate that clearly fits
    is_whole_project: bool = False  # the plates of the file are plates of this model


def fitting_plates(parsed: ParsedFile, file_name: str, model: KnownModel) -> FittingPlates | None:
    """None: the model is no candidate."""
    if not model.plates:
        return None

    if len(parsed.plates) > 1:
        is_whole = _matches_project(parsed, model)

        return FittingPlates((), None, is_whole_project=True) if is_whole else None

    [parsed_plate] = parsed.plates
    fits = [
        PlateFit(plate, plate_reasons(parsed, parsed_plate, file_name, plate))
        for plate in model.plates
    ]
    name = gcode_names.base_name(file_name, parsed)
    is_named = any(
        gcode_names.is_named_in(one, name)
        for one in (model.name, *(part.name for part in model.parts if part.name))
    )

    if not is_named and not any(fit.reasons for fit in fits):
        return None

    return FittingPlates(tuple(fits), clear_plate(fits))


def clear_plate(fits: Sequence[PlateFit]) -> UUID | None:
    """By a number or name in the file name; else by filaments, grams and time together."""
    for reason in ("plate_number", "plate_name", "same_figures"):
        found = [fit for fit in fits if reason in fit.reasons]

        if len(found) == 1:
            return found[0].plate.plate_id

        if found:
            return None

    return None


def plate_reasons(
    parsed: ParsedFile, parsed_plate: ParsedPlate, file_name: str, plate: PlateRequirement
) -> tuple[str, ...]:
    reasons = []
    is_gcode = gcode_names.is_gcode(parsed)
    # Its own number and name for a .gcode.3mf; a .gcode only has what is in the file name.
    number = gcode_names.plate_number_in(file_name) if is_gcode else parsed_plate.slicer_plate_id

    if number and plate_key(number) == plate_key(plate.slicer_plate_id):
        same_name = is_gcode or not parsed_plate.name or _is_same_name(parsed_plate, plate)
        reasons += ["plate_number"] if same_name else []

    is_default_name = normalised_name(plate.name) == f"plate {plate.slicer_plate_id}"

    if not is_default_name and (
        gcode_names.is_named_in(plate.name, gcode_names.base_name(file_name, parsed))
        if is_gcode
        else _is_same_name(parsed_plate, plate)
    ):
        reasons.append("plate_name")

    if has_same_figures(parsed, parsed_plate, plate):
        reasons.append("same_figures")

    return tuple(reasons)


def _is_same_name(parsed_plate: ParsedPlate, plate: PlateRequirement) -> bool:
    return bool(parsed_plate.name) and normalised_name(parsed_plate.name or "") == normalised_name(
        plate.name
    )


def has_same_figures(
    parsed: ParsedFile, parsed_plate: ParsedPlate, plate: PlateRequirement
) -> bool:
    """The same filaments, grams within 0.05 g and time within 60 s."""
    if parsed_plate.duration_s is None or plate.duration_s is None:
        return False

    if abs(parsed_plate.duration_s - plate.duration_s) > SECONDS_TOLERANCE:
        return False

    new = {
        (_folded(one.material), colour_name(None, one.colour_hex), one.channel): one.grams
        for one in parsed_plate.channels
        if one.grams != 0
    }
    old = {
        (
            _folded(one.material),
            colour_name(one.colour_name, one.colour_hex),
            one.channel,
        ): one.grams
        for one in plate.channels
        if one.grams != 0
    }

    # The waste of colour changes is in one kind of file and not in the other.
    if len(new) > 1 and gcode_names.is_gcode(parsed) and plate.colour_change_waste is None:
        return False

    return _agree(new, old)


type _Grams = Mapping[tuple[str | None, str | None, int], Decimal | None]


def _agree(new: _Grams, old: _Grams) -> bool:
    if not new or Counter(key[:2] for key in new) != Counter(key[:2] for key in old):
        return False

    pairs = zip(sorted(new.items(), key=_order), sorted(old.items(), key=_order), strict=True)

    return all(
        first is not None and second is not None and abs(first - second) <= GRAMS_TOLERANCE
        for (_, first), (_, second) in pairs
    )


def _order(
    entry: tuple[tuple[str | None, str | None, int], Decimal | None],
) -> tuple[str, str, Decimal]:
    (material, colour, _), grams = entry

    return material or "", colour or "", grams or Decimal(0)


def _folded(material: str | None) -> str | None:
    return material.casefold() if material else None


def _matches_project(parsed: ParsedFile, model: KnownModel) -> bool:
    """Every plate that the file holds has the number and name of a plate of the model."""
    known = {plate_key(plate.slicer_plate_id): plate for plate in model.plates}
    in_file = [plate for plate in parsed.plates if plate.has_slice or plate.channels]

    return bool(in_file) and all(
        (other := known.get(plate_key(plate.slicer_plate_id))) is not None
        and (not plate.name or _is_same_name(plate, other))
        for plate in in_file
    )
