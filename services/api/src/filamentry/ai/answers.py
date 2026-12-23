"""The shape of an answer to the owner's question: editable filters, evidence and named gaps."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from filamentry.core.quantities import Grams
from filamentry.library.contracts import FitResult, LibraryQuery, PrintOutcome


class LibraryFilter(BaseModel):
    """The library's filters as the owner sees and edits them."""

    text: str | None = None
    tags: list[str] = []
    collection: str | None = None
    material: str | None = None
    colour_name: str | None = None
    printer_name: str | None = None
    fit: FitResult | None = None
    last_outcome: PrintOutcome | None = None
    favourites_only: bool = False
    include_archived: bool = False

    def query(self) -> LibraryQuery:
        values = self.model_dump()
        values["tags"] = tuple(self.tags)

        return LibraryQuery(**values)


class PlateFilter(BaseModel):
    material: str | None = None
    colour_name: str | None = None
    max_grams: Grams | None = None
    max_duration_s: int | None = None


class RevisionEvidence(BaseModel):
    part_name: str | None  # None for simple models
    revision_id: UUID
    label: str
    fit: FitResult
    notes: str | None


class ModelHit(BaseModel):
    model_id: UUID
    name: str
    matched: dict[str, str]  # field -> the text that matched
    best_revisions: list[RevisionEvidence]


class PlateAnswer(BaseModel):
    plate_id: UUID
    model_id: UUID
    name: str
    copies: int | None  # None: the plate's contents are not set
    grams: Grams | None
    reserve_g: Grams | None  # with the planning margin
    duration_s: int | None
    estimate_stale: bool
    holds_older_version: bool
    printer_model: str | None
    nozzle_mm: str | None


class PrintEvidence(BaseModel):
    outcome: PrintOutcome
    material: str | None
    grams: Grams | None
    finished_at: datetime | None


class RevisionComparison(RevisionEvidence):
    prints: list[PrintEvidence]
    sizes: list[str]
    changes: list[str]  # against the revision before it


class Comparison(BaseModel):
    model_id: UUID
    model_name: str
    part_name: str | None
    revisions: list[RevisionComparison]


class Shortfall(BaseModel):
    plate_id: UUID
    plate_name: str
    channel: int
    material: str
    colour_name: str | None
    needed_g: Grams
    best_spool: str | None
    available_g: Grams | None
    shortfall_g: Grams
    after_other_plates: bool


class PrintCheck(BaseModel):
    attempt_id: UUID
    printer_id: UUID
    label: str | None
    frame_at: datetime | None  # None: no picture at all
    frame_is_old: bool
    detector: str  # "not_checked", "nothing_seen" or "possible_issue"
    checked_samples: int
    expected_samples: int
    possible_issues: list[str]


class ModelChoice(BaseModel):
    model_id: UUID
    name: str


class Answer(BaseModel):
    mode: Literal["ai", "plain_search"]
    intent: str
    sample: bool = False
    notice: str | None = None
    library_filter: LibraryFilter | None = None
    plate_filter: PlateFilter | None = None
    models: list[ModelHit] = []
    plates: list[PlateAnswer] = []
    plates_missing_estimate: list[PlateAnswer] = []
    comparisons: list[Comparison] = []
    shortfalls: list[Shortfall] = []
    print_checks: list[PrintCheck] = []
    # Set when something would be changed or queued: the owner has to confirm it first.
    needs_confirmation: bool = False
    suggest_for: list[ModelChoice] = []
    gaps: list[str] = []
