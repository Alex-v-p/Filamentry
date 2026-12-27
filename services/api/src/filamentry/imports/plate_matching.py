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
from filamentry.imports.objects import objects_on_plate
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
    plates: tuple[PlateFit, ...]  # none for a file with several: those find their own later
    only: UUID | None  # the one plate that clearly fits
    is_whole_project: bool = False  # the plates of the file are plates of this model


# Nearly every model has a plate 1, so a number alone says nothing about the model.
_SAYS_WHICH_MODEL = {"plate_name", "same_objects", "same_figures"}


def fitting_plates(parsed: ParsedFile, file_name: str, model: KnownModel) -> FittingPlates | None:
    """None: the model is no candidate."""
    if not model.plates:
        return None

    name = gcode_names.base_name(file_name, parsed)
    is_named = any(
        gcode_names.is_named_in(one, name)
        for one in (model.name, *(part.name for part in model.parts if part.name))
    )

    if len(parsed.plates) > 1:
        is_whole = _matches_project(parsed, file_name, model, is_named=is_named)

        return FittingPlates((), None, is_whole_project=is_whole) if is_whole or is_named else None

    [parsed_plate] = parsed.plates
    fits = [_fit(parsed, parsed_plate, file_name, plate, model) for plate in model.plates]

    if not is_named and not any(_SAYS_WHICH_MODEL & set(fit.reasons) for fit in fits):
        return None

    return FittingPlates(tuple(fits), clear_plate(fits))


def _fit(
    parsed: ParsedFile,
    parsed_plate: ParsedPlate,
    file_name: str,
    plate: PlateRequirement,
    model: KnownModel,
) -> PlateFit:
    reasons = plate_reasons(parsed, parsed_plate, file_name, plate)
    has_same_objects = _has_same_objects(parsed, parsed_plate, plate, model)

    if has_same_objects:
        reasons = (*reasons, "same_objects")
    elif has_same_objects is False:
        # Another plate that happens to have this number.
        reasons = tuple(one for one in reasons if one != "plate_number")

    return PlateFit(plate, reasons)


def _has_same_objects(
    parsed: ParsedFile, parsed_plate: ParsedPlate, plate: PlateRequirement, model: KnownModel
) -> bool | None:
    """Whether the plate holds everything that the file names on it. None: one of them is silent."""
    known = model.names_on_plate.get(plate.plate_id, frozenset())
    described = {entry.key: entry.name or entry.key for entry in parsed.objects}
    in_file = {
        gcode_names.comparable(described.get(key, key)) for key in objects_on_plate(parsed_plate)
    }

    if not known or not in_file:
        return None

    # The only object of a simple model is often called like its file.
    if len(model.parts) == 1:
        known |= {gcode_names.comparable(one) for one in model.file_names}

    return in_file <= known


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

    if not _has_default_name(plate) and (
        gcode_names.is_named_in(plate.name, gcode_names.base_name(file_name, parsed))
        if is_gcode
        else _is_same_name(parsed_plate, plate)
    ):
        reasons.append("plate_name")

    if has_same_figures(parsed, parsed_plate, plate):
        reasons.append("same_figures")

    return tuple(reasons)


def _has_default_name(plate: PlateRequirement) -> bool:
    return normalised_name(plate.name) == f"plate {plate.slicer_plate_id}"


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


def _matches_project(
    parsed: ParsedFile, file_name: str, model: KnownModel, *, is_named: bool
) -> bool:
    """Every plate in the file has the number, name and objects of a plate of the model, and
    something besides the numbers says that it is this model."""
    known = {plate_key(plate.slicer_plate_id): plate for plate in model.plates}
    in_file = [plate for plate in parsed.plates if plate.has_slice or plate.channels]
    reasons: set[str] = set()

    for parsed_plate in in_file:
        plate = known.get(plate_key(parsed_plate.slicer_plate_id))
        found = _fit(parsed, parsed_plate, file_name, plate, model).reasons if plate else ()

        if "plate_number" not in found:
            return False

        reasons.update(found)

    return bool(in_file) and (is_named or bool(_SAYS_WHICH_MODEL & reasons))
