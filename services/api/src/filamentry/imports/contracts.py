"""What other modules may know about slicer projects, plates and slices."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal
from uuid import UUID

from filamentry.core.signals import Provenance

MIN_PRINT_ESTIMATE_S = 60


class ImportStatus(StrEnum):
    QUEUED = "queued"
    PARSING = "parsing"
    READY = "ready"  # read, and waits for the owner to add it
    DONE = "done"  # filed in the library; a question may still wait for the owner
    FAILED = "failed"
    DUPLICATE = "duplicate"  # the same bytes are known: keep as another reference, or cancel
    CANCELLED = "cancelled"
    DISCARDED = "discarded"  # thrown away by the owner; its bytes go when the undo has passed


class PreviewVersion(StrEnum):
    """Of the 3D view: ``LIGHT`` can leave triangles out, so that a phone can show it."""

    LIGHT = "light"
    FULL = "full"


@dataclass(frozen=True)
class AddedItems:
    """What there is because of the file: of a model that was made for it, that is everything."""

    model_id: UUID
    is_new_model: bool
    plate_ids: tuple[UUID, ...]
    revision_ids: tuple[UUID, ...]
    # Plates that were there, and that the file gave other figures or contents.
    changed_plate_ids: tuple[UUID, ...]
    added_at: datetime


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


# --- Whether figures count (docs/design/D3.md, "When figures count as current") -------------------


class EstimateState(StrEnum):
    """Worked out at every read. Only a current estimate is planned, reserved or added up."""

    CURRENT = "current"
    OLD = "old"  # a value differs from the plate as it is now
    NOT_CONFIRMED = "not_confirmed"  # the file has no shape to compare, and nobody confirmed it
    COULDNT_COMPARE = "couldnt_compare"  # a value is known on one side only; counts as old
    INCOMPLETE = "incomplete"  # grams or the time are missing, or two totals disagree


type EstimateOrigin = Literal["project_3mf", "sliced_3mf", "gcode", "typed", "last_print"]
type FiguresPlace = Literal["in_use", "beside", "history"]


@dataclass(frozen=True)
class FilamentChoice:
    """A filament that the owner chose in place of the plate's own."""

    material: str | None
    colour_name: str | None


@dataclass(frozen=True)
class DateInFile:
    """A date as a file gives it. ``at`` None: the file only names the day."""

    day: date
    at: datetime | None = None


@dataclass(frozen=True)
class ComparedValue:
    """A row of "What is compared" that differs. The page makes the words."""

    row: str  # the code of the row, such as "infill"
    now: str | None = None
    made_for: str | None = None
    key: str | None = None  # which value of a row with several


@dataclass(frozen=True)
class DateNote:
    """What the slicing date says about a file without a shape ("By date")."""

    code: str
    moments: tuple[DateInFile, ...] = ()


@dataclass(frozen=True)
class EstimateVerdict:
    """The state of figures and why, as codes with values. Rows are in the order of D3."""

    state: EstimateState
    reason: str | None = None
    differences: tuple[ComparedValue, ...] = ()
    not_checked: tuple[str, ...] = ()  # known on one side only
    missing_in_both: tuple[str, ...] = ()
    not_compared: tuple[str, ...] = ()  # because another material is chosen
    by_date: DateNote | None = None
    # Whether a shape couldn't be read, and on which side.
    shape_reading: str = "read"
    # False: there is no project here, so the settings weren't compared.
    has_project: bool = True


@dataclass(frozen=True)
class ConflictValue:
    amount: Decimal
    origin: str


@dataclass(frozen=True)
class EstimateConflict:
    """Two values in one file for the same thing. Both are kept, and the owner decides."""

    kind: Literal["plate_total", "duration"]
    values: tuple[ConflictValue, ...]


@dataclass(frozen=True)
class FigureSummary:
    """A set of figures of a plate that isn't the one in use."""

    estimate_id: UUID
    origin: EstimateOrigin
    place: FiguresPlace
    state: EstimateState
    model_file_id: UUID | None
    # None: the plate's own filament.
    for_filaments: tuple[FilamentChoice, ...] | None = None
    waits_for_revision_id: UUID | None = None


@dataclass(frozen=True)
class PlateProject:
    """The file that the settings of the plate come from, and why it is that one."""

    model_file_id: UUID
    reason: str  # "only", "same", "date", "no_figures" or "answer"
    gone: Literal["deleted", "moved"] | None = None
    saved_at: DateInFile | None = None


@dataclass(frozen=True)
class SliceFirst:
    """Which file "Slice … first" names. None: "Slice this plate first", without a name."""

    model_file_id: UUID | None
    why: Literal["project", "newest_project", "stl", "none"]
    # The project that was here, when its file is gone.
    gone_file_id: UUID | None = None


@dataclass(frozen=True)
class ProjectQuestion:
    """ "Which one is your project now?" for one plate."""

    plate_id: UUID
    new_file_id: UUID
    here_file_id: UUID | None


@dataclass(frozen=True)
class FiguresChoice:
    """ "Which estimate counts": the owner can still choose the other one."""

    there_id: UUID
    new_id: UUID
    reason: str


@dataclass(frozen=True)
class ShapeRef:
    """The shape that a revision has, and the files that hold it."""

    fingerprints: tuple[str, ...]
    model_file_ids: tuple[UUID, ...]  # oldest first
    was_read: bool
    is_file_gone: bool = False


@dataclass(frozen=True)
class FigureSetView:
    """One set of figures with its lines, state and place."""

    summary: FigureSummary
    channels: tuple[ChannelRequirement, ...]
    not_used: tuple[int, ...]  # channels that the owner left out of these figures
    total_grams: Decimal | None
    duration_s: int | None
    state_of_grams: EstimateState
    verdict: EstimateVerdict
    shape_not_checked: bool
    # The answer about filament flushed between colours. None: nobody said.
    grams_include_waste: bool | None
    colour_change_waste: Literal["probably_missing"] | None
    conflicts: tuple[EstimateConflict, ...]
    is_confirmed: bool
    # "Is this the shape you sliced?" waits for an answer.
    asks_shape: bool
    more_file_ids: tuple[UUID, ...]  # files with the same figures
    # What was shown, for ``confirm_figures``: another outcome by then stores nothing.
    outcome_key: str


@dataclass(frozen=True)
class PlanFigures:
    """Grams and time that a new plan may reserve."""

    plate_id: UUID
    estimate_id: UUID
    channels: tuple[ChannelRequirement, ...]
    total_grams: Decimal | None
    duration_s: int | None
    colour_change_waste: Literal["probably_missing"] | None = None
    # The old grams of a plate that waits for its new slice (board K7). It can't be printed next.
    is_placeholder: bool = False


@dataclass(frozen=True)
class NotPlannable:
    plate_id: UUID
    # None: the plate has no figures at all.
    state: EstimateState | None


@dataclass(frozen=True)
class PrintChoice:
    """What a page or a planned print chooses in place of what the plate has. None: the same."""

    revision_ids: tuple[UUID, ...] = ()
    copies: tuple[PlateContent, ...] = ()
    filaments: tuple[FilamentChoice, ...] | None = None
    printer_model: str | None = None
    nozzle_mm: Decimal | None = None


@dataclass(frozen=True)
class FigureVerdict:
    """How one set of figures compares with a choice. It changes no place."""

    estimate_id: UUID
    verdict: EstimateVerdict


@dataclass(frozen=True)
class PlateChange:
    """What the owner changes on a plate in the app (E11). None: not changed."""

    filaments: tuple[FilamentChoice, ...] | None = None
    printer_model: str | None = None
    nozzle_mm: Decimal | None = None
    copies: tuple[PlateContent, ...] = ()


@dataclass(frozen=True)
class LastPrint:
    """The last good print of a plate, as a source of figures. Unknown grams aren't given."""

    attempt_id: UUID
    channels: tuple[ChannelRequirement, ...]
    duration_s: int
    # When it started: its figures are made for the plate as it was then.
    started_at: datetime | None
    contents: tuple[PlateContent, ...] | None = None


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
    # Its figures were made for another revision than the one in use. A project can still allow
    # that (planner).
    holds_older_version: bool
    slicer_plate_id: str  # as the slicer wrote it, leading zeros included
    name: str
    channels: tuple[ChannelRequirement, ...]
    total_grams: Decimal | None
    duration_s: int | None
    estimate_provenance: Provenance | None
    # There are figures, and they don't count.
    estimate_stale: bool
    # Whether purge, priming and support are in the grams. None: the slicer did not say.
    grams_include_waste: bool | None
    readiness: PlateReadiness
    slice_id: UUID | None
    printer_model: str | None
    nozzle_mm: Decimal | None
    # Conflicting figures found in the file, for review. Never summed or silently resolved.
    conflicts: tuple[EstimateConflict, ...] = ()
    # None: the plate has no figures.
    state: EstimateVerdict | None = None
    # The mark that stays with figures of a file without a shape, also once they are confirmed.
    shape_not_checked: bool = False
    estimate_origin: EstimateOrigin | None = None
    # Two or more filaments, and the grams probably leave out what a colour change takes.
    colour_change_waste: Literal["probably_missing"] | None = None
    # Current figures for another filament, and what stands beside or in the history.
    beside: tuple[FigureSummary, ...] = ()
    project: PlateProject | None = None
    slice_first: SliceFirst | None = None
    project_questions: tuple[ProjectQuestion, ...] = ()
    choices: tuple[FiguresChoice, ...] = ()
    # What the last whole project replaced of the changes made in the app (B34.22): ``now`` is
    # what the file has, ``made_for`` what was set here.
    replaced_changes: tuple[ComparedValue, ...] = ()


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
    """A total over several plates. Unknown parts are counted, never added as zero.

    Figures that don't count are unknown here. A total of which nothing is known is None.
    """

    known_grams: Decimal | None
    plates_without_grams: int
    known_duration_s: int | None
    plates_without_duration: int

    @property
    def complete(self) -> bool:
        return self.plates_without_grams == 0 and self.plates_without_duration == 0


# --- Many models at once --------------------------------------------------------------------------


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
