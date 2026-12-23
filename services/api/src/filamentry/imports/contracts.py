"""What other modules may know about slicer projects, plates and slices."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from filamentry.core.signals import Provenance


class ImportStatus(StrEnum):
    QUEUED = "queued"
    PARSING = "parsing"
    DONE = "done"  # read; a question may still wait for the owner
    FAILED = "failed"
    DUPLICATE = "duplicate"  # the same bytes are known: keep as another reference, or cancel
    CANCELLED = "cancelled"


class ImportTargetKind(StrEnum):
    NEW_MODEL = "new_model"
    MODEL = "model"
    REVISION = "revision"


@dataclass(frozen=True)
class ImportTarget:
    """Where the owner wants an uploaded file to go."""

    kind: ImportTargetKind = ImportTargetKind.NEW_MODEL
    model_id: UUID | None = None
    revision_id: UUID | None = None
    new_model_name: str | None = None


class PlateReadiness(StrEnum):
    """Different states on purpose: a saved model, a usable estimate and a real slice."""

    NO_ESTIMATE = "no_estimate"
    PARTIAL = "partial"  # some grams or the time are missing
    ESTIMATED = "estimated"  # grams and time known, from the slicer or entered by hand
    SLICED = "sliced"  # estimated, and a slice prepared for desktop Orca is stored


@dataclass(frozen=True)
class ChannelRequirement:
    """One material channel. ``grams`` is None when the slicer did not say."""

    channel: int
    material: str | None
    colour_name: str | None
    colour_hex: str | None
    grams: Decimal | None


@dataclass(frozen=True)
class PlateContent:
    """How many copies of one part revision a plate prints."""

    revision_id: UUID
    copies: int
    # Which material channels this part uses. None: not known for this file.
    channels: tuple[int, ...] | None = None


@dataclass(frozen=True)
class PlateRequirement:
    """Everything planning and matching need to know about one plate."""

    plate_id: UUID
    slicer_project_id: UUID | None
    model_file_id: UUID | None  # None for plates entered by hand
    estimate_id: UUID | None
    model_id: UUID  # the model whose project or estimate this plate came from
    # Several parts, copies and even models can share a plate, and a part can be on many plates.
    contents: tuple[PlateContent, ...]
    # Objects in the file that are not linked to a part yet. They are never guessed silently.
    unassigned_objects: tuple[str, ...]
    # False for a hand-made plate or a file without objects: "contents not set", never "empty".
    contents_known: bool
    # Contains a revision that is no longer in use. A project can still allow it (planner).
    holds_older_version: bool
    slicer_plate_id: str  # as the slicer wrote it, leading zeros included
    name: str
    channels: tuple[ChannelRequirement, ...]
    total_grams: Decimal | None
    duration_s: int | None
    estimate_provenance: Provenance | None
    estimate_stale: bool
    # Whether purge, priming and support are in the grams. None: the slicer did not say.
    grams_include_waste: bool | None
    readiness: PlateReadiness
    slice_id: UUID | None
    printer_model: str | None
    nozzle_mm: Decimal | None
    # Conflicting figures found in the file, for review. Never summed or silently resolved.
    conflicts: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExternalJobHint:
    """What the printer reported about a job that was started elsewhere."""

    label: str | None
    payload_sha256: str | None = None
    duration_s: int | None = None
    materials: tuple[str, ...] = ()


@dataclass(frozen=True)
class MatchCandidate:
    """``exact`` is true only for an identical payload; everything else needs the owner."""

    plate_id: UUID
    slice_id: UUID | None
    revision_ids: tuple[UUID, ...]
    score: float
    exact: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class PlateQuery:
    """Limits apply to known estimates only; ``max_grams`` is about the material asked for."""

    material: str | None = None
    colour_name: str | None = None
    max_grams: Decimal | None = None
    max_duration_s: int | None = None
    revision_ids: tuple[UUID, ...] | None = None


@dataclass(frozen=True)
class PlateSearchResult:
    """Plates without an estimate are listed apart: they neither match nor fail the limits."""

    matching: tuple[PlateRequirement, ...]
    missing_estimate: tuple[PlateRequirement, ...]


@dataclass(frozen=True)
class NewPlate:
    """A plate entered by hand, with its estimate. No file is needed.

    ``source_key`` makes the creation repeatable: the same key returns the same plate.
    """

    model_id: UUID
    name: str
    contents: tuple[PlateContent, ...]
    channels: tuple[ChannelRequirement, ...] = ()
    total_grams: Decimal | None = None
    duration_s: int | None = None
    slicer_plate_id: str | None = None  # None: numbered after the model's other plates
    provenance: Provenance = Provenance.MANUAL
    source_key: str | None = None


@dataclass(frozen=True)
class KnownTotals:
    """A total over several plates. Unknown parts are counted, never added as zero."""

    known_grams: Decimal
    plates_without_grams: int
    known_duration_s: int
    plates_without_duration: int

    @property
    def complete(self) -> bool:
        return self.plates_without_grams == 0 and self.plates_without_duration == 0


# --- Many models at once --------------------------------------------------------------------------


class EstimateState(StrEnum):
    """Whether an estimate may be used for a plan. Only a current one ever counts as fitting."""

    CURRENT = "current"
    OLD = "old"  # the plate changed since it was sliced
    NOT_CONFIRMED = "not_confirmed"  # the file has no shape to compare, and nobody confirmed it


@dataclass(frozen=True)
class PlateFacts:
    """One plate of a model with its estimate, without what only its own page needs."""

    plate_id: UUID
    name: str
    slicer_plate_id: str  # as the slicer wrote it, leading zeros included
    contents: tuple[PlateContent, ...]
    # False: ``contents`` lists only what is known, possibly nothing.
    contents_known: bool
    # The names of the colours are filled in from their codes.
    channels: tuple[ChannelRequirement, ...]
    total_grams: Decimal | None
    estimate_provenance: Provenance | None
    estimate_state: EstimateState | None  # None: there is no estimate
    # Two or more colours from a file that probably leaves out the colour-change waste.
    waste_missing: bool


@dataclass(frozen=True)
class ModelFileFacts:
    plates: tuple[PlateFacts, ...]  # in slicer order
    # Since when the watched folder of its files is out of reach. None: it isn't, or it has none.
    folder_offline_since: datetime | None
    # A file of it is still being read.
    is_being_added: bool


@dataclass(frozen=True)
class ImportProgress:
    """Files of the watched folder that are being added now."""

    done: int
    total: int
