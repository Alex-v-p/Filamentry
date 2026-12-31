"""What other modules may know about the library."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from filamentry.core.signals import Provenance
from filamentry.library.contracts_browse import (
    NOT_PRINTED,
    RECENTLY_OPENED,
    UNKNOWN,
    WITHOUT_COLLECTION,
    ArchivedMatch,
    Choice,
    Correction,
    FilterChoices,
    FitState,
    LibraryCounts,
    LibraryQuery,
    LibrarySort,
    LicenceGroup,
    ModelSuggestion,
    NameOffer,
    NameSuggestion,
    NearMisses,
    PartCount,
    PrintedWithin,
    PrintResult,
    Ranking,
    Reason,
    RecentSearch,
    ResultChoice,
    ResultLayout,
    SearchOutcome,
    SizeClass,
    SourceKind,
    SuggestedTagMatch,
    SuggestionOrigin,
    Suggestions,
    TextRange,
    UnconfirmedPrint,
    WithoutFilter,
)
from filamentry.library.contracts_names import (
    BulkItem,
    BulkResult,
    CollectionInfo,
    DeletedFile,
    DeletionPreview,
    KeptFile,
    LostFilter,
    OtherName,
    Refusal,
    SavedChange,
    TagAddedBy,
    TagInfo,
    TagOverview,
)
from filamentry.library.contracts_page import (
    FitLinkEnd,
    FitReason,
    FitResult,
    FitSave,
    MeasuredSize,
    ModelEdit,
    RelatedAnswer,
    RemovedFile,
    RevisionSize,
    SizeMm,
    SizeOrigin,
    SizeUnit,
    UnitSave,
)

# The parts about browsing, names and the page of a model stand in their own files.
__all__ = [
    "NOT_PRINTED",
    "RECENTLY_OPENED",
    "UNKNOWN",
    "WITHOUT_COLLECTION",
    "ArchivedMatch",
    "BulkItem",
    "BulkResult",
    "Choice",
    "CollectionInfo",
    "Correction",
    "CreatedModel",
    "DeletedFile",
    "DeletionPreview",
    "DerivativeKind",
    "Filament",
    "FileRole",
    "FilterChoices",
    "FitLinkEnd",
    "FitNote",
    "FitReason",
    "FitResult",
    "FitSave",
    "FitState",
    "GeometryFacts",
    "ImportedPrint",
    "KeptFile",
    "LibraryCounts",
    "LibraryQuery",
    "LibrarySort",
    "LicenceGroup",
    "LostFilter",
    "MeasuredSize",
    "ModelContext",
    "ModelEdit",
    "ModelSuggestion",
    "NameOffer",
    "NameSuggestion",
    "NearMisses",
    "NewModel",
    "NewModelFile",
    "NewPart",
    "NewRevision",
    "OtherName",
    "PartContext",
    "PartCount",
    "PartInfo",
    "PartKind",
    "PrintFact",
    "PrintOutcome",
    "PrintResult",
    "PrintedWithin",
    "Ranking",
    "Reason",
    "RecentSearch",
    "Refusal",
    "RelatedAnswer",
    "RemovedFile",
    "ReportedPrints",
    "ResultChoice",
    "ResultLayout",
    "RevisionContext",
    "RevisionRef",
    "RevisionSize",
    "SavedChange",
    "SearchHit",
    "SearchOutcome",
    "SizeClass",
    "SizeMm",
    "SizeOrigin",
    "SizeUnit",
    "SourceKind",
    "StoredFileInfo",
    "SuggestedTagMatch",
    "SuggestionOrigin",
    "Suggestions",
    "TagAddedBy",
    "TagAppliedBy",
    "TagInfo",
    "TagOverview",
    "TagState",
    "TagSuggestion",
    "TextRange",
    "UnconfirmedPrint",
    "UnitSave",
    "UnknownContentsPrint",
    "WithoutFilter",
]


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
    # Every triangle, made when it is asked for. After a failure its path names no file.
    PREVIEW_FULL = "preview_full"
    COMPONENT_LIST = "component_list"
    # A read that ended without a picture. Its path names no file.
    NO_THUMBNAIL = "no_thumbnail"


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
    attribution: str | None = None
    # The file it is made from, for the history: "From comb.3mf."
    file_name: str | None = None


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
    # Needed when the model still has its one unnamed part and that part already has revisions.
    first_part_name: str | None = None


@dataclass(frozen=True)
class NewRevision:
    """A version of one part. The other parts of the model keep their own versions."""

    part_id: UUID
    label: str
    notes: str | None = None
    fit: FitResult = FitResult.UNTESTED
    # The answer to "Use this one from now on". False: the revision in use is stored as the
    # owner's choice. None: nobody was asked, such as for a file of a watched folder. It then comes
    # into use, unless the owner chose another one himself or another one fits.
    use_now: bool | None = None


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
    """``unit`` is None when the format does not say; ``unit_provenance`` tells who decided.

    ``is_closed`` False: the mesh has holes. None: nobody checked.
    """

    size_x: Decimal
    size_y: Decimal
    size_z: Decimal
    unit: str | None
    unit_provenance: Provenance | None
    triangle_count: int
    component_count: int | None
    is_closed: bool | None = None
    # Of a file with several plates: the size of what is on each, as (x, y, z) in the same unit.
    plate_sizes: tuple[tuple[Decimal, Decimal, Decimal], ...] = ()


@dataclass(frozen=True)
class Filament:
    """A filament that a part or a model needs. A value that nobody knows is None."""

    material: str | None
    colour_name: str | None
    colour_hex: str | None = None


@dataclass(frozen=True)
class RevisionRef:
    model_id: UUID
    model_name: str
    part_id: UUID
    part_name: str | None
    revision_id: UUID
    revision_label: str
    fit: FitResult
    # The owner deleted it, or removed its part. It can come back, and older things still name it.
    is_deleted: bool = False

    @property
    def is_proven(self) -> bool:
        """Only a confirmed fit proves a revision; a successful print alone does not."""
        return self.fit is FitResult.FIT_CONFIRMED


@dataclass(frozen=True)
class FitNote:
    revision_id: UUID
    verdict: FitResult
    note: str | None
    noted_on: date
    attempt_id: UUID | None = None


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


@dataclass(frozen=True)
class UnknownContentsPrint:
    """A finished print of a model's plate, when it is not known everything that was on it.

    Which parts and how many good copies it gave is unknown, never 0. What is known about the
    plate is reported beside it, as a ``PrintFact`` per revision.
    """

    attempt_id: UUID
    model_id: UUID
    outcome: PrintOutcome
    finished_at: datetime | None
    printer_name: str | None = None
    material: str | None = None
    colour_name: str | None = None
    plate_grams: Decimal | None = None
    duration_s: int | None = None
    notes: str | None = None
    simulated: bool = False


@dataclass(frozen=True)
class ReportedPrints:
    """What the printer module reported about one model."""

    facts: tuple[PrintFact, ...] = ()
    # The attempts of which not everything on the plate is known.
    with_unknown_contents: frozenset[UUID] = frozenset()


class TagState(StrEnum):
    MANUAL = "manual"  # typed by the owner
    SUGGESTED = "suggested"  # proposed, not yet decided
    ACCEPTED = "accepted"
    REJECTED = "rejected"  # also a removed tag; kept so that it never comes back by itself
    LOCKED = "locked"  # the owner pinned it


class TagAppliedBy(StrEnum):
    """Who let a proposal become a tag."""

    OWNER = "owner"
    AUTOMATIC = "automatic"


@dataclass(frozen=True)
class TagSuggestion:
    """A proposal for one tag. It stays a suggestion until it is accepted."""

    origin: SuggestionOrigin

    model_id: UUID
    tag: str
    evidence: dict[str, Any]
    proposal_id: UUID


@dataclass(frozen=True)
class ImportedPrint:
    """History from before the app, which has no attempt. Everything unknown stays None."""

    revision_id: UUID
    outcome: PrintOutcome
    finished_at: datetime | None = None
    printer_name: str | None = None
    material: str | None = None
    colour_name: str | None = None
    grams: Decimal | None = None
    notes: str | None = None
    simulated: bool = False
    # How many were on the plate. The grams of one follow from it.
    copies: int | None = None
    copies_good: int | None = None
    copies_failed: int | None = None


@dataclass(frozen=True)
class SearchHit:
    """``matched`` maps a field name to the text that matched, so a result can show its evidence.

    The best revisions are the ones to reuse, one per part in the model's order: a confirmed fit
    outranks a newer, untested revision. A part without any revision is left out.
    """

    model_id: UUID
    model_name: str
    score: float  # higher is better; only comparable within one answer
    matched: dict[str, str]
    best_revisions: tuple[RevisionRef, ...]


@dataclass(frozen=True)
class RevisionContext:
    ref: RevisionRef
    notes: str | None
    file_names: tuple[str, ...]
    geometry: tuple[GeometryFacts, ...]
    prints: tuple[PrintFact, ...]
    # History from before the app, which has no attempt.
    imported_prints: tuple[ImportedPrint, ...] = ()
    # Those that became one with it when parts were merged, under their own names. Their files and
    # prints are among the ones above.
    merged: tuple[RevisionRef, ...] = ()

    @property
    def refs(self) -> tuple[RevisionRef, ...]:
        """For who looks for every revision that plates, prints and files can name."""
        return (self.ref, *self.merged)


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
    # Any revision may have been on these: one without prints of its own is not "never printed".
    prints_with_unknown_contents: tuple[UnknownContentsPrint, ...] = ()
