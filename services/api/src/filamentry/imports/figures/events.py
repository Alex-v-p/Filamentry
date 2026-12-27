"""What can happen to a plate: the events E1 to E23 of docs/design/D3.md, as values.

E8 (a revision is only added) and E18 (names, tags, notes) change nothing, so they have no event.
Neither has comparing. Every event carries all it needs, so a plate can be worked out from its
events alone.

What figures were made for never depends on what is undone or put back later. So the events that say
it carry the plate of their moment: ``fold.recorded`` adds it once, when they happen.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from filamentry.imports.figures.facts import (
    FigureSet,
    Filament,
    Line,
    Moment,
    PlateFacts,
    PlateObject,
    ShapeAnswer,
)
from filamentry.imports.figures.which_project import Gone, ProjectFile


@dataclass(frozen=True)
class ShapeGiven:
    """A file brings a shape for a revision: E12, E13 and E22, and the first file of a revision.

    The same shape as the revision has only adds the file to it.
    """

    revision: str
    part: str
    # Usually one; several when the owner said that different objects are one part.
    shapes: tuple[PlateObject, ...]
    file: str
    added_at: Moment
    drop: str | None = None
    has_save_date: bool = False
    # "Sliced again": one more accepted shape, the revision keeps its own.
    is_accepted_beside: bool = False

    @property
    def key(self) -> str:
        """One file can hold the shape of the revision and an accepted one beside it."""
        return f"{self.file}+" if self.is_accepted_beside else self.file


@dataclass(frozen=True)
class ContentsSet:
    """The parts on the plate with their copies, as they are linked or entered."""

    objects: tuple[PlateObject, ...]
    at: Moment
    # False: it was not known before, so it is filled in and nothing changed (E11).
    is_change: bool = False
    # The owner entered them here: these copies count, and the shapes were known all along.
    is_entered: bool = False
    # The objects of its file, with their copies, when the owner named all there is on the plate.
    # Whatever is no part then is nothing, for as long as the plate has these same objects.
    named_objects: Mapping[str, int] | None = None
    # What was on the plate, when nobody knew it before this event.
    filled_in: PlateFacts | None = None


@dataclass(frozen=True)
class PartsLinked:
    """Objects were linked to a part, or parts were merged or split. The copies stay what they are:
    those follow from the project and from what was set here."""

    # The part of each revision that is about another one now.
    parts: Mapping[str, str] = field(default_factory=dict)
    # The ones among them that were split off to a new part. A merge that is undone gives a revision
    # back to its own part, and then the plate prints again what it did before the merge.
    split_off: frozenset[str] = frozenset()
    # Which part and revision the objects of the files are, by their name.
    links: tuple[PlateObject, ...] = ()
    # Parts that are merged into those of the plate, also when it never held them.
    merged: frozenset[str] = frozenset()
    filled_in: PlateFacts | None = None  # as in ``ContentsSet``


@dataclass(frozen=True)
class FileJoined:
    """E1, E2, E3, E7, E16 and the new place of E14: what a file says about this plate."""

    file: str
    # Set for a 3MF with the shapes and settings of the plate, never for a sliced file.
    project: ProjectFile | None = None
    figures: FigureSet | None = None
    # The whole project came again: the file counts, and what was changed here goes.
    is_whole_project: bool = False
    # The model has one part, so any 3MF of it is the whole project, unless it was sliced for
    # another filament.
    has_one_part: bool = False
    # A new version of a project that the plate comes from, so its parts and copies can differ.
    is_same_project_again: bool = False
    # The part of each revision in it, or that the owner named for it.
    part_of: Mapping[str, str] = field(default_factory=dict)
    # The owner ticked "I sliced the plate as it is now" while adding it.
    is_confirmed: bool = False
    # The plate at that moment.
    plate: PlateFacts | None = None


@dataclass(frozen=True)
class FiguresTyped:
    """E5. Made for the plate as it is at this moment."""

    figures: FigureSet
    # The plate at that moment.
    plate: PlateFacts | None = None


@dataclass(frozen=True)
class PrintSaid:
    """All that was known of a print when its figures were made."""

    lines: tuple[Line, ...]
    duration_s: int
    started_at: datetime | None = None
    # The copies of each revision, in the order of their IDs. None: not known.
    contents: tuple[tuple[str, int], ...] | None = None


@dataclass(frozen=True)
class LastPrintRecorded:
    """E6. ``figures.made_for`` is the plate at the start of that print."""

    figures: FigureSet
    # A correction of any of this makes other figures, also with the same grams and time.
    said: PrintSaid | None = None


@dataclass(frozen=True)
class FiguresConfirmed:
    """E4: "I sliced it as it is now"."""

    figures: str
    # The plate at that moment.
    plate: PlateFacts | None = None


@dataclass(frozen=True)
class FiguresChosen:
    """ "Use these figures": changes only the place."""

    figures: str


@dataclass(frozen=True)
class FiguresCompleted:
    """The owner names a missing colour, or picks one of two totals. Nothing else changes."""

    figures: str
    lines: tuple[Line, ...]
    total_grams: Decimal | None
    duration_s: int | None
    has_conflict: bool = False
    has_time_conflict: bool = False


@dataclass(frozen=True)
class RevisionInUse:
    """E9 and E10."""

    part: str
    revision: str
    at: Moment
    drop: str | None = None


@dataclass(frozen=True)
class PlateChanged:
    """E11: what the owner sets here. None: not touched."""

    at: Moment
    filaments: tuple[Filament, ...] | None = None
    settings: Mapping[str, str] = field(default_factory=dict)  # printer and nozzle
    copies: Mapping[str, int] = field(default_factory=dict)  # per part
    # The plate before and after it, when this names something that nobody knew.
    filled_in: tuple[PlateFacts, PlateFacts] | None = None


@dataclass(frozen=True)
class ShapeAnswered:
    """E12: "Is this the shape you sliced?" for one set of figures."""

    figures: str
    answer: ShapeAnswer
    # The plate at that moment, and its objects as their file has them.
    plate: PlateFacts | None = None
    objects: tuple[PlateObject, ...] = ()


@dataclass(frozen=True)
class FileGone:
    """E14 for the plate it leaves, and E15 for a deleted file."""

    file: str
    how: Gone
    # Set: only this revision loses it. The file can be with another revision of the plate by now.
    revision: str | None = None


@dataclass(frozen=True)
class FileReadAgain:
    """E17. The same content, in which more was found."""

    file: str
    # As the project of the plate has it, and as its figures were made for.
    facts: PlateFacts
    made_for: PlateFacts | None = None
    saved_at: Moment | None = None
    sliced_at: Moment | None = None


@dataclass(frozen=True)
class ProjectAnswered:
    """E21: "Which one is your project now?"."""

    file: str
    # False: the project here stays.
    is_new_file: bool


@dataclass(frozen=True)
class ProjectKept:
    """The owner undid that ``instead_of`` became the project by itself in place of ``file``.

    While this stands ``instead_of`` is a file that lost, whichever file is the project. It counts
    from the moment that this file joined, so the plate is worked out again.
    """

    file: str
    instead_of: str


@dataclass(frozen=True)
class UnitChanged:
    """E23: the unit of the STL that gave a revision its shape."""

    revision: str
    # As they are in the new unit.
    shapes: tuple[PlateObject, ...]
    # That STL. When another file gave the shape since, nothing changes. None: whichever gave it.
    file: str | None = None


type Event = (
    ShapeGiven
    | ContentsSet
    | PartsLinked
    | FileJoined
    | FiguresTyped
    | LastPrintRecorded
    | FiguresConfirmed
    | FiguresChosen
    | FiguresCompleted
    | RevisionInUse
    | PlateChanged
    | ShapeAnswered
    | FileGone
    | FileReadAgain
    | ProjectAnswered
    | ProjectKept
    | UnitChanged
)


@dataclass(frozen=True)
class Numbered:
    """An event with its number on the plate, which gives the order."""

    number: int
    event: Event
