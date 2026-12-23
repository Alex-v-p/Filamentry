"""What other modules may know about the library."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from filamentry.core.signals import Provenance


class FitResult(StrEnum):
    """The owner's latest verdict on a revision. A confirmed fit can outrank a newer revision."""

    UNTESTED = "untested"
    FIT_CONFIRMED = "fit_confirmed"
    POOR_FIT = "poor_fit"
    FAILED = "failed"


class PartKind(StrEnum):
    NEEDED = "needed"
    OPTIONAL = "optional"
    TEST = "test"  # a test print: never counts towards a finished model, but can hold a fit gate


class FileRole(StrEnum):
    MODEL = "model"  # STL or 3MF: parsed for geometry, plates and previews
    CAD_SOURCE = "cad_source"
    IMAGE = "image"
    DOCUMENT = "document"
    OTHER = "other"


class DerivativeKind(StrEnum):
    THUMBNAIL = "thumbnail"  # small image for browsing
    PREVIEW_MESH = "preview_mesh"  # light mesh for the viewer
    COMPONENT_LIST = "component_list"


class PrintOutcome(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class StoredFileInfo:
    id: UUID
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class NewModel:
    name: str
    description: str | None = None
    creator: str | None = None
    origin: str | None = None
    source_url: str | None = None
    licence: str | None = None
    notes: str | None = None
    tags: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    collections: tuple[str, ...] = ()


@dataclass(frozen=True)
class CreatedModel:
    """A new model always has one part. Simple models keep just that one and never mention it."""

    model_id: UUID
    part_id: UUID


@dataclass(frozen=True)
class NewPart:
    """Something that is printed as one piece and can be replaced on its own.

    The mesh components inside one file (the two halves of a sleeve) are not parts. A design cut
    into pieces that are printed separately has one part per piece. ``name`` None is only for the
    part of a simple model, which goes by the model's name.
    """

    model_id: UUID
    name: str | None
    quantity: int = 1  # how many one finished model needs
    kind: PartKind = PartKind.NEEDED


@dataclass(frozen=True)
class NewRevision:
    """A version of one part. The other parts of the model keep their own versions."""

    part_id: UUID
    label: str
    notes: str | None = None
    fit: FitResult = FitResult.UNTESTED


@dataclass(frozen=True)
class NewModelFile:
    """A named reference from a revision to stored bytes. Many references can share the bytes.

    Plates and manual estimates belong to the reference, never to the shared bytes.
    """

    model_id: UUID
    # None: the file covers the whole model, such as a slicer project with several parts.
    revision_id: UUID | None
    stored_file_id: UUID
    display_name: str
    role: FileRole
    # Where a watched file came from, relative to its root. Never an absolute host path.
    watched_path: str | None = None


@dataclass(frozen=True)
class GeometryFacts:
    """``unit`` is None when the format does not say; ``unit_provenance`` tells who decided."""

    size_x: Decimal
    size_y: Decimal
    size_z: Decimal
    unit: str | None
    unit_provenance: Provenance | None
    triangle_count: int
    component_count: int | None


@dataclass(frozen=True)
class RevisionRef:
    model_id: UUID
    model_name: str
    part_id: UUID
    part_name: str | None
    revision_id: UUID
    revision_label: str
    fit: FitResult


@dataclass(frozen=True)
class PartInfo:
    part_id: UUID
    model_id: UUID
    name: str | None
    quantity: int
    kind: PartKind
    best_revision: RevisionRef | None


@dataclass(frozen=True)
class PrintFact:
    """A finished attempt of one revision, reported by the printer module.

    One per attempt and revision: a plate can hold parts of several models.
    ``grams`` is what this revision used, or None when a shared plate has only a total, which is
    then given in ``plate_grams``.
    """

    attempt_id: UUID
    revision_id: UUID
    outcome: PrintOutcome
    # Copies that are neither good nor failed have not been checked.
    copies: int | None
    copies_good: int | None
    copies_failed: int | None
    finished_at: datetime | None
    printer_name: str | None = None
    material: str | None = None
    colour_name: str | None = None
    grams: Decimal | None = None
    grams_provenance: Provenance | None = None
    plate_grams: Decimal | None = None
    duration_s: int | None = None
    notes: str | None = None
    simulated: bool = False


class SuggestionOrigin(StrEnum):
    AI = "ai"
    SAMPLE_AI = "sample_ai"  # canned output of the fake provider
    RULE = "rule"  # size, material or colours; works without AI


@dataclass(frozen=True)
class TagSuggestion:
    """A proposal for one tag. It stays a suggestion until it is accepted."""

    origin: SuggestionOrigin

    model_id: UUID
    tag: str
    evidence: dict[str, Any]
    proposal_id: UUID


@dataclass(frozen=True)
class LibraryQuery:
    """The library's filters. The owner's screen and AI proposals use the same ones."""

    text: str | None = None
    tags: tuple[str, ...] = ()
    collection: str | None = None
    material: str | None = None
    colour_name: str | None = None
    printer_name: str | None = None
    fit: FitResult | None = None
    last_outcome: PrintOutcome | None = None
    favourites_only: bool = False
    include_archived: bool = False


@dataclass(frozen=True)
class SearchHit:
    """``matched`` maps a field name to the text that matched, so a result can show its evidence.

    The best revisions are the ones to reuse, one per part in the model's order: a confirmed fit
    outranks a newer, untested revision. A part without any revision is left out.
    """

    model_id: UUID
    model_name: str
    score: float
    matched: dict[str, str]
    best_revisions: tuple[RevisionRef, ...]


@dataclass(frozen=True)
class RevisionContext:
    ref: RevisionRef
    notes: str | None
    file_names: tuple[str, ...]
    geometry: tuple[GeometryFacts, ...]
    prints: tuple[PrintFact, ...]


@dataclass(frozen=True)
class PartContext:
    part_id: UUID
    name: str | None
    quantity: int
    kind: PartKind
    revisions: tuple[RevisionContext, ...]


@dataclass(frozen=True)
class ModelContext:
    """Everything the library knows about one model, as evidence for summaries and tags."""

    model_id: UUID
    name: str
    description: str | None
    creator: str | None
    origin: str | None
    source_url: str | None
    licence: str | None
    notes: str | None
    tags: tuple[str, ...]
    aliases: tuple[str, ...]
    collections: tuple[str, ...]
    parts: tuple[PartContext, ...] = field(default=())
