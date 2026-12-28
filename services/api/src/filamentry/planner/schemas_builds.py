"""Requests and answers of projects, the draft, pieces, fit checks and adding models."""

from datetime import datetime
from enum import StrEnum
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.imports.contracts import EstimateState
from filamentry.library.contracts_page import FitReason
from filamentry.planner.contracts import MaterialState
from filamentry.planner.plan_contracts import BuildProgress, DraftKind, FitCheckAnswer, RowStatus
from filamentry.planner.schemas_draft import Copies, DraftChange, PartChoice
from filamentry.planner.schemas_plan import PlateView, SpoolInPlan, TimesView

# --- The draft ------------------------------------------------------------------------------------


class DraftEntryView(BaseModel):
    field: str
    kind: DraftKind
    change: DraftChange
    sentence: str  # "Frame is optional"
    changed_at: UtcInstant
    is_used: bool  # false: its project is stopped


class DraftView(BaseModel):
    version: int
    count: int  # of the changes that are used
    changes: list[DraftEntryView]


class DraftUpdate(BaseModel):
    """Every change is stored at once. There is no version to send: per field the last one counts,
    also between two devices."""

    changes: list[DraftChange] = Field(min_length=1, max_length=200)


class DraftDiscarded(BaseModel):
    version: int
    event_id: UUID | None  # for Undo. Null: the draft was empty


# --- What to print --------------------------------------------------------------------------------


class ColourCount(BaseModel):
    colour_name: str | None
    colour_hex: str | None
    plates: int


class EditLineView(BaseModel):
    channel: int
    material: str | None
    colour_name: str | None
    colour_hex: str | None
    grams: Grams | None
    estimate_state: EstimateState | None
    rule: str  # "Any black PETG", "Matte black PETG", "Always Black C"


class EditPlateView(BaseModel):
    """A plate as it is with the draft. What has started can't be changed, except its copies."""

    plate_id: UUID
    number: str | None
    name: str | None
    part_names: list[str]
    run_ids: list[UUID]
    status: RowStatus | None  # only of a print that happened; null: not started
    can_be_changed: bool
    can_be_removed: bool  # false: it is the only plate, or it started
    copies: int
    fewest_copies: int  # printed plus printing
    is_optional: bool
    overnight: Literal["as_rules", "always", "never"]
    never_overnight_is_possible: bool
    after_plate_ids: list[UUID]
    can_go_after: list[UUID]  # plates that don't wait for this one
    waits_for_fit_of: list[UUID]
    has_fit_check: bool
    is_left_out: bool
    pinned_places: list[int]
    lines: list[EditLineView]
    duration_s: Seconds | None
    waste_missing: bool


class EditTotals(BaseModel):
    """Of the plates with current figures. ``without`` names the others."""

    plates: int
    grams: Grams | None
    duration_s: Seconds | None
    without: list[PlateView]


class EditPartView(BaseModel):
    part_id: UUID
    is_included: bool


class EditProjectView(BaseModel):
    project_id: UUID
    model_id: UUID
    name: str | None
    has_several_parts: bool
    sets: int
    is_demo: bool
    deadline_at: UtcInstant | None
    when_late: Literal["plan_anyway", "do_not_plan"] | None
    colours: list[ColourCount]
    needed: EditTotals
    with_optional: EditTotals | None  # null: there are no optional plates
    # The stored choice of "Parts and colours". A part that isn't here was never chosen or left
    # out: nobody knows, so the page asks.
    parts: list[EditPartView]
    plates: list[EditPlateView]


class EditView(BaseModel):
    draft_version: int
    has_changes: bool
    can_calculate: bool  # changes, or plates that wait without a plan
    projects: list[EditProjectView]


# --- Projects -------------------------------------------------------------------------------------


class ProjectStatus(StrEnum):
    """The first that applies, in this order (D5, "Project status")."""

    PROBLEM = "problem"
    TO_CONFIRM = "to_confirm"
    WAITS_FOR_FIT = "waits_for_fit"
    PRINTING = "printing"
    NEXT_PRINT = "next_print"
    FITS_NOW = "fits_now"  # not planned
    NOT_PLANNED = "not_planned"
    FINISHED = "finished"
    STOPPED = "stopped"


class ProjectFilter(StrEnum):
    OPEN = "open"
    NEEDS_YOU = "needs_you"
    FINISHED = "finished"  # and stopped


class ProjectSort(StrEnum):
    NEXT_PRINT = "next_print"
    NEWEST = "newest"
    NAME = "name"
    DEADLINE = "deadline"


class PartProgressView(BaseModel):
    part_id: UUID
    name: str | None
    kind: str
    needed: int
    ready: int
    printing: int
    to_confirm: int
    planned: int
    still_to_do: int
    spare: int


class RevisionQuestionView(BaseModel):
    """Good pieces of an older revision that don't count, as long as nobody answered "Keep the one
    I have" or "Print it again". The answer goes to ``projects/{id}/revisions/{revision_id}``."""

    revision_id: UUID
    part_id: UUID
    part_name: str | None
    revision_label: str
    in_use_label: str
    pieces: int


class GoodPrintView(BaseModel):
    """Good pieces of one print that belong to this project."""

    attempt_id: UUID
    revision_id: UUID
    pieces: int


class ProgressView(BaseModel):
    """How far a project is. ``plates_unknown`` prints have contents that nobody knows: their pieces
    are missing in the numbers, and are never 0."""

    project_id: UUID
    pieces_ready: int
    pieces_needed: int
    plates_unknown: int
    plates_done: int
    plates_total: int
    is_complete: bool
    parts: list[PartProgressView]
    revision_questions: list[RevisionQuestionView]
    # Empty by default: an answer that was stored before this field can be sent again.
    good_prints: list[GoodPrintView] = []

    @classmethod
    def of(cls, progress: BuildProgress) -> Self:
        return cls.model_validate(progress, from_attributes=True)


class ProjectView(BaseModel):
    project_id: UUID
    version: int
    model_id: UUID
    name: str | None
    sets: int
    is_demo: bool
    status: ProjectStatus
    reason: str | None  # the problem, as a sentence
    # The proposal that shows the problem.
    proposal_id: UUID | None
    progress: ProgressView
    next_print: PlateView | None
    next_start_at: UtcInstant | None
    ends_at: UtcInstant | None
    end_is_tentative: bool
    deadline_at: UtcInstant | None
    closed_at: UtcInstant | None
    is_first: bool


class ProjectsView(BaseModel):
    """The counts are over all projects, not over the rows that were loaded."""

    items: list[ProjectView]
    total: int
    limit: int
    offset: int
    open: int
    needs_you: int
    finished: int


class OlderPiecesQuestion(BaseModel):
    """Good pieces that were printed before the first build of this model. Q21 asks whether they
    count, above the parts. Nothing is chosen for you."""

    model_id: UUID
    model_name: str
    revision_id: UUID
    part_name: str | None
    revision_label: str
    is_in_use: bool
    pieces: int  # at most what is needed, without those that count for another build


class OlderPiecesView(BaseModel):
    questions: list[OlderPiecesQuestion]


class OlderPiecesAnswer(BaseModel):
    revision_id: UUID
    use_them: bool
    offered: int = Field(ge=1)  # the number of pieces that the page showed


class NewProject(BaseModel):
    """One ticked model. A model with one part has no ``parts``.

    ``printed_before`` answers the questions about older pieces. While one is open the request is
    refused with ``pieces_not_answered``, and with ``pieces_taken`` when fewer pieces are left than
    the page showed. Both name the questions, and nothing is made.
    """

    model_id: UUID
    sets: Copies = 1
    parts: list[PartChoice] = []
    printed_before: list[OlderPiecesAnswer] = Field(default=[], max_length=200)
    # "Build another one": never more copies of the open project.
    is_another_one: bool = False


class AddModelsRequest(BaseModel):
    """All chosen models together: all are added, or none."""

    models: list[NewProject] = Field(min_length=1, max_length=200)


class ModelsAdded(BaseModel):
    project_ids: list[UUID]  # in the order of the request
    has_accepted_plan: bool  # without one the page goes on to calculate


class RevisionAnswer(BaseModel):
    """ "Keep the one I have" or "Print it again", once for all prints of that revision in this
    project. ``may_be_printed``: "Print revision 1 anyway"."""

    counts: bool
    may_be_printed: bool = False


class ProgressChanged(BaseModel):
    progress: ProgressView
    event_id: UUID | None  # for Undo. Null: nothing changed


# --- Pieces ---------------------------------------------------------------------------------------


class PieceMove(BaseModel):
    """Gives a good spare piece of one project to another one."""

    attempt_id: UUID
    revision_id: UUID
    count: int = Field(ge=1, le=999)
    from_project_id: UUID
    to_project_id: UUID


class PiecesFailed(BaseModel):
    """ "This one doesn't work", after the print was confirmed. The grams stay as they are."""

    attempt_id: UUID
    revision_id: UUID
    count: int = Field(ge=1, le=999)
    # Only pieces of this build fail. null: any of the print, first those that nobody misses.
    project_id: UUID | None = None


class PiecesChanged(BaseModel):
    projects: list[ProgressView]
    event_id: UUID


# --- Fit checks -----------------------------------------------------------------------------------


class FitPartAnswer(BaseModel):
    part_id: UUID
    answer: FitCheckAnswer


class FitPlateAnswer(BaseModel):
    """At "Doesn't fit" at least one part and one reason; the reason goes for all those parts."""

    run_id: UUID
    parts: list[FitPartAnswer] = Field(min_length=1)
    reason: FitReason | None = None
    note: str | None = Field(default=None, max_length=2000)
    photo_id: UUID | None = None
    new_version_at: UtcInstant | None = None


class FitAnswers(BaseModel):
    plates: list[FitPlateAnswer] = Field(min_length=1, max_length=50)


class FitSaved(BaseModel):
    event_id: UUID
    all_fit: bool
    is_open: bool  # a plate without an answer, or "Not sure yet"
    # The page of "Save the answer only" offers to see the change.
    needs_new_plan: bool


class FitPartView(BaseModel):
    part_id: UUID
    revision_id: UUID
    name: str | None
    good_pieces: int | None
    answer: FitCheckAnswer | None  # null: not answered


class FitPlateView(BaseModel):
    plate: PlateView
    times: TimesView
    can_answer: bool  # the print has ended
    is_confirmed: bool
    parts: list[FitPartView]
    reason: FitReason | None
    note: str | None
    photo_id: UUID | None
    new_version_at: UtcInstant | None


class FitView(BaseModel):
    """The checks of one project that belong together. Empty: no fit check is waiting."""

    project_id: UUID | None
    project_name: str | None
    plates: list[FitPlateView]
    waiting: list[PlateView]
    next_plate: PlateView | None  # when all fit
    next_start_at: UtcInstant | None
    new_version_default_at: UtcInstant | None  # today's next swap


# --- Adding models --------------------------------------------------------------------------------


class AddModelsFilter(StrEnum):
    ALL = "all"
    HAS_ESTIMATE = "has_estimate"  # current figures for every plate
    FITS_FILAMENT = "fits_filament"


class ModelToAdd(BaseModel):
    model_id: UUID
    name: str
    is_demo: bool
    is_in_plan: bool  # it has an open project, so its copies are added to that
    has_several_parts: bool
    plates: int
    can_be_added: bool
    why_not: str | None  # a code, such as ``no_file``
    grams: Grams | None
    duration_s: Seconds | None
    estimate_state: EstimateState | None
    fits: MaterialState
    spool: SpoolInPlan | None
    added_at: datetime


class ModelsToAdd(BaseModel):
    items: list[ModelToAdd]
    total: int
    limit: int
    offset: int
    all: int
    has_estimate: int
    fits_filament: int
