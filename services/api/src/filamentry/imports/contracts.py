"""What other modules may know about slicer projects, plates and slices."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from filamentry.core.signals import Provenance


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
    # Contains a revision that is no longer in use. Not plannable unless the owner allows it.
    holds_older_version: bool
    older_version_allowed: bool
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
