"""What is known of a plate and of a set of figures, as plain values."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from filamentry.imports.figures.rows import Settings

# --- Moments --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Moment:
    """A date from a file: a full time, or only a day in the time zone of the installation."""

    day: date
    at: datetime | None = None

    @property
    def is_only_day(self) -> bool:
        return self.at is None


def is_before(first: Moment, second: Moment) -> bool:
    """Only said with two full times, or with two different days."""
    if first.at is not None and second.at is not None:
        return first.at < second.at

    return first.day < second.day


def is_same_time(first: Moment, second: Moment) -> bool:
    """Neither is known to be before the other."""
    return not is_before(first, second) and not is_before(second, first)


# --- The plate ------------------------------------------------------------------------------------

type Vector = tuple[Decimal, Decimal, Decimal]

FULL_SIZE: Vector = (Decimal(1), Decimal(1), Decimal(1))


@dataclass(frozen=True)
class Placement:
    """How some copies of an object lie on the plate. None: not known, as for an STL."""

    copies: int = 1
    scale: Vector | None = FULL_SIZE
    # The side of the object that lies down, as a direction in the object's own axes.
    down: Vector | None = None
    # The shape with its scale. Equal ones are the same, whichever file scaled the object.
    placed_shape: str | None = None


def copies_of(placements: tuple[Placement, ...], copies: int) -> tuple[Placement, ...]:
    """Another number of copies, lying like the first one."""
    if sum(one.copies for one in placements) == copies or not placements:
        return placements

    return (replace(placements[0], copies=copies),)


NONE = "none"


@dataclass(frozen=True)
class PlateObject:
    """One separately printed shape on a plate, with all its copies."""

    placements: tuple[Placement, ...] = (Placement(),)
    # The shape without its scale. None: it wasn't read, or the file has none.
    shape: str | None = None
    # The content of the file whose shape couldn't be read; only the same content is the same then.
    unread_in: str | None = None
    # Further shapes that the owner accepted for this revision ("sliced again").
    accepted: frozenset[str] = frozenset()
    part: str | None = None
    revision: str | None = None
    name: str | None = None
    # "none", or a hash of the painted triangles or of the profile. None: the file can't say.
    painted_supports: str | None = None
    painted_colours: str | None = None
    height_profile: str | None = None
    # Print settings of this object that differ from those of its plate. None: not known.
    settings: Settings | None = None
    # The owner doesn't know the unit of the STL that gave the shape, so it is read as mm (E23).
    is_size_unknown: bool = False

    @property
    def copies(self) -> int:
        return sum(placement.copies for placement in self.placements)


@dataclass(frozen=True)
class PlateFilament:
    material: str | None = None
    colour: str | None = None  # a colour name as in D4, never a code
    channel: int | None = None
    settings: Settings = field(default_factory=dict)
    # False: the project has it, but doesn't say whether this plate uses it.
    is_used: bool = True


@dataclass(frozen=True)
class PlateFacts:
    """A plate as one file, or the app, describes it. What isn't named is missing, never guessed."""

    # None: nobody knows what is on it.
    objects: tuple[PlateObject, ...] | None = None
    filaments: tuple[PlateFilament, ...] | None = None
    settings: Settings = field(default_factory=dict)
    # The content of the file that all of this came from, while nothing was changed since.
    content: str | None = None
    # A project or sliced file with settings of its own, or a plate that has a project.
    has_project: bool = False
    # The file has objects, but doesn't say which of them are on this plate.
    leaves_objects_out: bool = False

    @property
    def materials(self) -> frozenset[str]:
        used = [one for one in self.filaments or () if one.is_used]

        return frozenset(one.material.casefold() for one in used if one.material)

    @property
    def revisions(self) -> frozenset[tuple[str, str]]:
        """Which revision of which part is on it, for the parts that are known."""
        return frozenset(
            (one.part, one.revision) for one in self.objects or () if one.part and one.revision
        )


@dataclass(frozen=True)
class Filament:
    """A filament as the owner chooses it, in place of the plate's own."""

    material: str | None
    colour: str | None

    @property
    def key(self) -> tuple[str, str]:
        return (self.material or "").casefold(), (self.colour or "").casefold()


def with_filaments(plate: PlateFacts, chosen: tuple[Filament, ...]) -> PlateFacts:
    """The plate with another material or colour on it. The slicer's values go with the material."""
    before = [one for one in plate.filaments or () if one.is_used]
    filaments = []

    for index, filament in enumerate(chosen):
        settings: Mapping[str, str] = before[index].settings if index < len(before) else {}
        channel = before[index].channel if index < len(before) else index + 1
        filaments.append(PlateFilament(filament.material, filament.colour, channel, settings))

    return replace(plate, filaments=tuple(filaments), content=None)


# --- Figures --------------------------------------------------------------------------------------


class Origin(StrEnum):
    PROJECT_3MF = "project_3mf"
    SLICED_3MF = "sliced_3mf"
    GCODE = "gcode"
    TYPED = "typed"
    LAST_PRINT = "last_print"

    @property
    def is_slicer(self) -> bool:
        return self in (Origin.PROJECT_3MF, Origin.SLICED_3MF, Origin.GCODE)


class ShapeAnswer(StrEnum):
    """To "Is this the shape you sliced?"."""

    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Line:
    """The grams of one filament. ``not_used`` is not the same as unknown."""

    channel: int
    grams: Decimal | None = None
    material: str | None = None
    colour: str | None = None
    not_used: bool = False


@dataclass(frozen=True)
class Confirmation:
    """ "I sliced the plate as it is now": the plate as it was, and what the file said then."""

    number: int
    plate: PlateFacts
    file: PlateFacts


@dataclass(frozen=True)
class FigureSet:
    """Grams and time with their source and the plate they were made for."""

    id: str
    origin: Origin
    made_for: PlateFacts = PlateFacts()
    lines: tuple[Line, ...] = ()
    total_grams: Decimal | None = None
    duration_s: int | None = None
    # Two totals, or two times, disagree, and the owner didn't choose yet.
    has_conflict: bool = False
    has_time_conflict: bool = False
    # True: the comparison needs no confirmation. Typed figures hold the shape of the plate then.
    holds_shape: bool = True
    # Another filament that the owner chose this set for. None: the plate's own.
    for_filaments: tuple[Filament, ...] | None = None
    # Revisions that the owner named for this file.
    given_to: frozenset[str] = frozenset()
    # The revisions on the plate when the figures joined it.
    joined_with: frozenset[tuple[str, str]] = frozenset()
    # The plate had no shape then, so a shape that comes later is asked about (E12).
    joined_without_shape: bool = False
    # False: nobody knows which plate they were made for, as for a print without a start.
    is_plate_known: bool = True
    sliced_at: Moment | None = None
    is_sliced_later_than_now: bool = False
    file: str | None = None
    drop: str | None = None
    # Two or more filaments, and the grams probably leave out what a colour change takes.
    misses_waste: bool = False
    # The number of the event that brought it: "newest" is the moment of saving in the library.
    number: int = 0
    confirmations: tuple[Confirmation, ...] = ()
    # Per shape (or revision, for one without a shape) what the owner answered.
    shape_answers: Mapping[str, ShapeAnswer] = field(default_factory=dict)
    # The number of the last answer that wasn't "Yes".
    refused_number: int = 0

    @property
    def is_complete(self) -> bool:
        return self.duration_s is not None and not self.has_time_conflict and self.knows_grams

    @property
    def knows_grams(self) -> bool:
        if self.has_conflict:
            return False

        if not self.lines:
            return self.total_grams is not None

        return any(not line.not_used for line in self.lines) and all(
            line.not_used or line.grams is not None for line in self.lines
        )

    @property
    def knows_some_grams(self) -> bool:
        """Also when only the grams of another colour are missing."""
        if self.has_conflict or not self.lines:
            return self.knows_grams

        return any(not line.not_used and line.grams is not None for line in self.lines)

    @property
    def used_filaments(self) -> int:
        return sum(not line.not_used and line.grams != 0 for line in self.lines)
