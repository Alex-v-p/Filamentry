"""Tags that simple rules suggest without AI (D8, "Suggested tags"). Facts in, tags out. No I/O.

A rule only speaks about what is known: a missing size, colour or plate count gives no tag. What
the owner already has or refused is left out by the caller.
"""

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

SMALL_UP_TO_MM = Decimal(50)
LARGE_OVER_MM = Decimal(200)

_MM_PER_UNIT = {
    "um": Decimal("0.001"),
    "mm": Decimal(1),
    "cm": Decimal(10),
    "inch": Decimal("25.4"),
    "ft": Decimal("304.8"),
    "m": Decimal(1000),
}


@dataclass(frozen=True)
class PartSize:
    """The longest side of one part in its newest revision."""

    longest_side: Decimal | None
    unit: str | None  # None: the file doesn't say
    # The unit is an assumption of the app or the owner, not something the file says.
    is_unit_assumed: bool = False


@dataclass(frozen=True)
class TagFacts:
    parts: Sequence[PartSize]
    materials: Sequence[str]
    colours: Sequence[str] | None  # None: not known, or not of every channel
    plates: int | None


class TagReason(StrEnum):
    LONGEST_SIDE = "longest_side"
    MATERIAL = "material"
    COLOURS = "colours"
    PLATES = "plates"


@dataclass(frozen=True)
class RuleTag:
    """A suggestion with the facts for its reason: "Longest side is 27 mm, assumed mm"."""

    tag: str
    reason: TagReason
    longest_side_mm: Decimal | None = None
    is_unit_assumed: bool = False
    colours: tuple[str, ...] = ()
    plates: int | None = None


def rule_tags(facts: TagFacts) -> tuple[RuleTag, ...]:
    return (*_size(facts.parts), *_materials(facts), *_colours(facts), *_plates(facts))


def _size(parts: Sequence[PartSize]) -> Iterator[RuleTag]:
    """The size of the largest part. Exactly 50 mm is small, exactly 200 mm isn't large."""
    known = [(side, part) for part in parts if (side := _side_mm(part)) is not None]

    if not known:
        return

    side, largest = max(known, key=lambda item: item[0])

    if side > LARGE_OVER_MM:
        tag = "large"
    elif side <= SMALL_UP_TO_MM and len(known) == len(parts):
        # With a part of unknown size nobody knows which one is the largest.
        tag = "small"
    else:
        return

    yield RuleTag(
        tag,
        TagReason.LONGEST_SIDE,
        longest_side_mm=side,
        is_unit_assumed=largest.is_unit_assumed,
    )


def _side_mm(part: PartSize) -> Decimal | None:
    per_unit = _MM_PER_UNIT.get(part.unit) if part.unit else None

    if per_unit is None or part.longest_side is None or part.longest_side <= 0:
        return None

    return part.longest_side * per_unit


def _materials(facts: TagFacts) -> Iterator[RuleTag]:
    for material in _distinct(facts.materials):
        yield RuleTag(material, TagReason.MATERIAL)


def _colours(facts: TagFacts) -> Iterator[RuleTag]:
    colours = _distinct(facts.colours or ())

    if len(colours) > 1:
        tag = "two colours" if len(colours) == 2 else "multicolour"
        yield RuleTag(tag, TagReason.COLOURS, colours=colours)


def _plates(facts: TagFacts) -> Iterator[RuleTag]:
    if facts.plates is not None and facts.plates > 1:
        yield RuleTag(f"{facts.plates} plates", TagReason.PLATES, plates=facts.plates)


def _distinct(names: Iterable[str]) -> tuple[str, ...]:
    """Every name once, in the order given, whatever its capitals."""
    by_key: dict[str, str] = {}

    for name in names:
        if tidy := " ".join(name.split()):
            by_key.setdefault(tidy.casefold(), tidy)

    return tuple(by_key.values())
