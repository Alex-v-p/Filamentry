"""What the page of a model, "Print again" and the file menu get from this module (D2).

Codes and values only; the web app makes the words. ``catalogue`` passes these on, so they are part
of the public contract of this module.
"""

from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.core.text import StorableText
from filamentry.imports.contracts import EstimateState
from filamentry.imports.figure_schemas import (
    DateInFileOut,
    FigureSetOut,
    PlateProjectOut,
    ProjectQuestionOut,
    SliceFirstOut,
)
from filamentry.imports.schemas import PlateContentModel

# --- The plates of a revision ---------------------------------------------------------------------


class TotalKind(StrEnum):
    KNOWN = "known"
    AT_LEAST = "at_least"  # the figures of a plate or a colour are missing or don't count
    # Colour-change waste is probably missing somewhere, so the amounts are never added up.
    PER_COLOUR = "per_colour"
    UNKNOWN = "unknown"


class ColourGrams(BaseModel):
    material: str | None
    colour_name: str | None
    colour_hex: str | None
    grams: Grams | None


class FiguresTotal(BaseModel):
    """All plates of a revision together. An unknown part is never 0."""

    kind: TotalKind
    grams: Grams | None  # null as well for ``per_colour``
    per_colour: list[ColourGrams]  # only for ``per_colour``
    # Of how many plates not all grams, or not the time, are known.
    plates_without_grams: int
    duration_s: Seconds | None  # what is known of it
    plates_without_time: int


class PlateFiguresOut(BaseModel):
    plate_id: UUID
    name: str
    number: str  # as the slicer wrote it
    contents: list[PlateContentModel]
    contents_known: bool
    unassigned_objects: list[str]
    # The figures that stand in the place of the estimate, whether they count or not.
    figures: FigureSetOut | None
    # The other ones that stand beside it, the newest first. Not those of the history.
    beside: list[FigureSetOut]
    project: PlateProjectOut | None
    slice_first: SliceFirstOut | None
    project_questions: list[ProjectQuestionOut]


class RevisionPlatesOut(BaseModel):
    revision_id: UUID
    # False: the figures are compared with this revision, which would first have to come into use.
    is_in_use: bool
    plates: list[PlateFiguresOut]
    total: FiguresTotal


class ModelPlateFiguresOut(BaseModel):
    """Every plate of the model, for a model with several parts (D10)."""

    plates: list[PlateFiguresOut]
    total: FiguresTotal


# --- The file to print ----------------------------------------------------------------------------


class FilePlate(BaseModel):
    plate_id: UUID
    name: str
    number: str


class FolderPlace(BaseModel):
    """Never the path on the server: the name of the folder and the path inside it."""

    folder_name: str
    path: str


class FileToPrint(BaseModel):
    """The original to open in the slicer. What the file doesn't say is null."""

    model_file_id: UUID
    name: str
    size_bytes: int
    revision_id: UUID | None
    revision_label: str | None
    plates: list[FilePlate]  # those of this print that are printed from it
    plates_in_file: int | None
    sliced_at: DateInFileOut | None
    slicer: str | None
    printer_model: str | None
    nozzle_mm: str | None
    added_at: UtcInstant
    place: FolderPlace | None  # null: uploaded, and kept in Filamentry
    missing_since: UtcInstant | None  # gone from its folder; the copy can still be downloaded


class SliceReason(StrEnum):
    """Why there is no file to print yet."""

    FIGURES_FROM_GCODE = "figures_from_gcode"
    FIGURES_ENTERED = "figures_entered"
    FIGURES_FROM_LAST_PRINT = "figures_from_last_print"
    SLICED_BEFORE_CHANGE = "sliced_before_change"
    ONLY_ESTIMATES = "only_estimates"  # the file has figures and nothing that can be printed
    OTHER_FILAMENT = "other_filament"  # nothing is sliced for the filament of this print
    NEVER_SLICED = "never_sliced"


class NamedFile(BaseModel):
    model_file_id: UUID
    name: str | None
    place: FolderPlace | None = None
    can_be_downloaded: bool = True


class SliceNote(BaseModel):
    """ "Slice sleeve-b.stl first", for the plates that have no file to print."""

    plates: list[FilePlate]
    reason: SliceReason
    # The file with the figures, or the one that was sliced before the change.
    because_of: NamedFile | None
    slice_first: NamedFile | None  # null: "There is no file to open here"
    # The project that was here, when it was deleted or moved.
    gone_project: NamedFile | None


class FileChoice(BaseModel):
    """A row of "Change"."""

    model_file_id: UUID
    name: str
    plate_ids: list[UUID]
    state: EstimateState  # the worst one of its plates
    is_chosen: bool


class FilesToPrint(BaseModel):
    files: list[FileToPrint]
    slice_first: list[SliceNote]
    choices: list[FileChoice]


# --- The menu of a file ---------------------------------------------------------------------------


class FileRevisionIn(BaseModel):
    revision_id: UUID


class FileNameIn(BaseModel):
    # The rules about a file name are checked where it is stored.
    name: Annotated[StorableText, Field(max_length=1_000)]


class PlateStateNow(BaseModel):
    plate_id: UUID
    name: str
    state: EstimateState | None  # null: no figures


class FileActionOut(BaseModel):
    """What the message says after it."""

    model_file_id: UUID
    # The entry that ``POST /imports/figure-events/{event_id}/undo`` takes back. Null: no Undo.
    event_id: UUID | None = None
    # A file with figures that joined no plate: the owner says which one it is for.
    asks_plate: bool = False
    plates: list[PlateStateNow] = []


class FigureEventUndone(BaseModel):
    event_id: UUID  # the entry about the undo, which can be undone too
