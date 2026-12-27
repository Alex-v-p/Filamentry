"""The purpose that is suggested for a new part, from its name (D10, "Purpose of a new part").

Only a suggestion: the owner sees where it came from, and what is saved is his choice.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from filamentry.imports.objects import objects_on_plate
from filamentry.imports.parsing.types import ParsedPlate
from filamentry.library.contracts import PartKind

_TEST = {"test", "tests", "gauge", "calibration", "coupon"}
_OPTIONAL = {"optional", "spare"}
# Whole words, so not "latest". An underscore, a dash and a dot separate words too.
_BETWEEN_WORDS = re.compile(r"[\W_]+")


class PurposeFrom(StrEnum):
    PART_NAME = "part_name"  # "From its name"
    PLATE_NAME = "plate_name"  # "From the name of its plate"


@dataclass(frozen=True)
class NewPart:
    """A part that a file proposes. ``object_keys`` are its objects in that file."""

    name: str
    object_keys: Sequence[str]


@dataclass(frozen=True)
class SuggestedPurpose:
    kind: PartKind = PartKind.NEEDED
    # None: nothing says something else than "Needed".
    source: PurposeFrom | None = None


NEEDED = SuggestedPurpose()


def suggest_purposes(
    parts: Sequence[NewPart], plates: Sequence[ParsedPlate], *, has_needed_part: bool
) -> list[SuggestedPurpose]:
    """One per part, in the same order.

    ``has_needed_part``: the model keeps a needed part whatever these are. When no needed part
    would be left, nothing is suggested.
    """
    found = [_of(part, plates) for part in parts]

    if has_needed_part or any(one.kind is PartKind.NEEDED for one in found):
        return found

    return [NEEDED for _ in parts]


def _of(part: NewPart, plates: Sequence[ParsedPlate]) -> SuggestedPurpose:
    kind = purpose_in(part.name)

    if kind is not None:
        return SuggestedPurpose(kind, PurposeFrom.PART_NAME)

    plate = _only_plate(part, plates)
    kind = purpose_in(plate.name) if plate is not None and plate.name else None

    return NEEDED if kind is None else SuggestedPurpose(kind, PurposeFrom.PLATE_NAME)


def purpose_in(name: str) -> PartKind | None:
    words = {word.casefold() for word in _BETWEEN_WORDS.split(name)}

    if words & _TEST:
        return PartKind.TEST

    return PartKind.OPTIONAL if words & _OPTIONAL else None


def _only_plate(part: NewPart, plates: Sequence[ParsedPlate]) -> ParsedPlate | None:
    """The plate that holds this part alone, when no other plate has it."""
    own_keys = set(part.object_keys)
    with_part = [plate for plate in plates if own_keys & objects_on_plate(plate).keys()]

    if len(with_part) != 1 or not objects_on_plate(with_part[0]).keys() <= own_keys:
        return None

    return with_part[0]
