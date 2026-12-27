"""Bodies of the catalogue's routes. Facts and codes only; the web app makes the words."""

from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.pagination import Page
from filamentry.core.quantities import Grams, UtcInstant
from filamentry.core.signals import Reading
from filamentry.imports.contracts import EstimateState
from filamentry.library.contracts import (
    Choice,
    CollectionInfo,
    DeletionPreview,
    FilterChoices,
    LibraryCounts,
    LostFilter,
    Refusal,
    SearchOutcome,
    Suggestions,
)
from filamentry.library.schemas_browse import ModelSummary, PreviewState
from filamentry.planner.contracts import (
    GramsSource,
    MaterialVerdict,
    PieceFacts,
    PlanFacts,
    PlannedPlate,
    PlateRef,
    SpoolRef,
)
from filamentry.printer.contracts import SourceKind
from filamentry.spools.contracts import SlotContent, SlotKind

ModelIds = Annotated[list[UUID], Field(min_length=1, max_length=500)]


# --- The list, its filters and the contents list --------------------------------------------------


class CatalogueList(Page[ModelSummary]):
    search: SearchOutcome | None  # None without search words


class OnHandCounts(BaseModel):
    """How many models "Fits filament on hand" puts in each section."""

    fits: int
    cannot_judge: int
    does_not_fit: int


class CatalogueChoices(BaseModel):
    """Per choice how many models are left with it, while the other filters stay as they are."""

    total: int  # with every filter as it is now
    library: FilterChoices
    estimates: list[Choice]
    # Null while the filter is off; ``GET /catalogue/fits`` has the numbers then.
    on_hand: OnHandCounts | None


class SavedSearchCount(BaseModel):
    id: UUID
    name: str
    version: int
    models: int  # how many match now
    lost_filters: list[LostFilter]


class CatalogueContents(BaseModel):
    """The contents list beside the grid. Every number but ``archived`` leaves out archived ones."""

    counts: LibraryCounts
    collections: list[CollectionInfo]
    saved_searches: list[SavedSearchCount]


# --- Rows with a small picture --------------------------------------------------------------------


class ModelRow(BaseModel):
    """What a row needs to show and open a model, and to choose its button."""

    id: UUID
    name: str
    is_demo: bool
    favourite: bool
    preview_state: PreviewState
    preview_file_id: UUID | None
    needed_parts: int
    good_prints: int
    has_file: bool


class FitRow(BaseModel):
    model: ModelRow
    verdict: MaterialVerdict


class FitsAnswer(BaseModel):
    """Every model that passes the other filters stands in one of the three."""

    fits: list[FitRow]  # in the order of the list
    cannot_judge: list[FitRow]  # those that wait for a print first, then by last opened
    does_not_fit: list[FitRow]  # by last opened


class CheckAgain(BaseModel):
    model_ids: ModelIds
    loaded_only: bool = False


class CheckedAgain(BaseModel):
    verdicts: list[MaterialVerdict]


class GramRow(BaseModel):
    """One model, for its plate that needs the least of the chosen filament."""

    model: ModelRow
    plate: PlateRef | None  # None: no plate, or the grams are those of the last print
    plates_total: int
    more_matching_plates: int
    material: str | None  # None: unknown, or more than one filament
    colour_name: str | None
    grams: Grams | None  # without the spare
    source: GramsSource | None
    estimate_state: EstimateState | None
    waste_missing: bool
    reserve_g: Grams | None  # with the spare
    # What the grams mean for the spools. Null when they are unknown, old or not confirmed.
    on_spools: MaterialVerdict | None
    # "Planned tonight at 19:16, 27 g reserved", with "Open plan". Null: this plate isn't in the
    # accepted plan, or it has started.
    planned: PlannedPlate | None


class GramsAnswer(BaseModel):
    """The rows of "Filament needed". Only ``matches`` counts as a result."""

    matches: list[GramRow]
    no_estimate: list[GramRow]
    material_unknown: list[GramRow]


# --- Facts for the tiles --------------------------------------------------------------------------


class FactState(StrEnum):
    READY = "ready"
    UNAVAILABLE = "unavailable"  # it couldn't be read now: "Status unknown"


class FactGroup[T](BaseModel):
    """Each group loads on its own, so one that fails leaves the others."""

    state: FactState
    value: T | None  # ready and null: there is nothing to tell


class RunningPrint(BaseModel):
    attempt_id: UUID
    name: str | None
    progress_pct: Reading[float]


class PrintFacts(BaseModel):
    running: RunningPrint | None
    to_confirm: int


class NeededGrams(BaseModel):
    """What the needed plates take together, without the spare."""

    known_g: Grams | None  # None: nothing is known
    is_complete: bool  # False with ``known_g``: "at least"
    unknown_plates: list[PlateRef]
    pieces_not_counted: int  # "At least 25 g, 1 piece not counted"
    waste_missing: bool
    source: GramsSource | None  # the least certain one


class FilamentFacts(BaseModel):
    grams: NeededGrams
    on_hand: MaterialVerdict


class FileFacts(BaseModel):
    folder_offline_since: UtcInstant | None
    is_being_added: bool


class ModelFacts(BaseModel):
    model_id: UUID
    prints: FactGroup[PrintFacts]
    plan: FactGroup[PlanFacts]
    # Of a model with several parts that is, or was, being built.
    pieces: FactGroup[PieceFacts]
    filament: FactGroup[FilamentFacts]
    files: FactGroup[FileFacts]


# --- Spools ---------------------------------------------------------------------------------------


class SlotOut(BaseModel):
    slot_kind: SlotKind
    channel: int | None
    content: SlotContent
    spool: SpoolRef | None


class LoadedSpools(BaseModel):
    """The line under "Only spools in the printer"."""

    source: SourceKind
    has_printer: bool  # False: "No printer connected."
    slots: list[SlotOut]  # in slot order
    # False: the printer never said which slots it has. ``slots`` are those that the owner filled
    # in, and with none of them "All slots are unknown."
    slots_known: bool
    holder: SlotOut
    # False: no printer and nothing on the holder, so there is nothing to choose.
    can_be_chosen: bool


class SpoolSuggestion(BaseModel):
    spool: SpoolRef
    material: str
    colour_name: str | None
    colour_hex: str | None
    net_g: Grams | None  # None: never weighed
    is_used_up: bool
    is_demo: bool


class CatalogueSuggestions(BaseModel):
    spool: SpoolSuggestion | None  # only for a whole code
    library: Suggestions


# --- Archive and delete ---------------------------------------------------------------------------


class ArchiveRequest(BaseModel):
    model_ids: ModelIds
    archived: bool


class DeletionOut(BaseModel):
    preview: DeletionPreview
    # Why it can't be deleted now. None: it can.
    refusal: Refusal | None


class ModelDeleted(BaseModel):
    id: UUID


class UndoSeveral(BaseModel):
    """The entries of one action that was made in several tries."""

    event_ids: Annotated[list[UUID], Field(min_length=1, max_length=100)]


class DoneSeveral(BaseModel):
    """One new entry per undone one; sending these puts everything back."""

    event_ids: list[UUID]
