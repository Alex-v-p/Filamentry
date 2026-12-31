"""What the routes about figures take and return. Reasons are codes; the web app makes the words."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.core.text import StorableText
from filamentry.imports.contracts import EstimateOrigin, EstimateState, FiguresPlace
from filamentry.imports.figures.facts import ShapeAnswer


class FromAttributes(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class DateInFileOut(FromAttributes):
    day: date
    at: UtcInstant | None  # null: the file only names the day


class ComparedValueOut(FromAttributes):
    row: str
    now: str | None
    made_for: str | None
    key: str | None


class DateNoteOut(FromAttributes):
    code: str
    moments: list[DateInFileOut]


class EstimateVerdictOut(FromAttributes):
    """The state of figures, and why. Rows are codes, in the order of "What is compared"."""

    state: EstimateState
    reason: str | None
    differences: list[ComparedValueOut]
    not_checked: list[str]
    missing_in_both: list[str]
    not_compared: list[str]
    by_date: DateNoteOut | None
    shape_reading: str
    has_project: bool


class ConflictValueOut(FromAttributes):
    amount: Decimal
    origin: str


class EstimateConflictOut(FromAttributes):
    kind: Literal["plate_total", "duration"]
    values: list[ConflictValueOut]


class FilamentChoiceModel(FromAttributes):
    material: Annotated[StorableText, Field(max_length=60)] | None = None
    colour_name: Annotated[StorableText, Field(max_length=60)] | None = None


class FigureSummaryOut(FromAttributes):
    estimate_id: UUID
    origin: EstimateOrigin
    place: FiguresPlace
    state: EstimateState
    model_file_id: UUID | None
    for_filaments: list[FilamentChoiceModel] | None
    waits_for_revision_id: UUID | None


class PlateProjectOut(FromAttributes):
    model_file_id: UUID
    reason: str
    gone: Literal["deleted", "moved"] | None
    saved_at: DateInFileOut | None


class SliceFirstOut(FromAttributes):
    model_file_id: UUID | None
    why: Literal["project", "newest_project", "stl", "none"]
    gone_file_id: UUID | None


class ProjectQuestionOut(FromAttributes):
    plate_id: UUID
    new_file_id: UUID
    here_file_id: UUID | None


class FiguresChoiceOut(FromAttributes):
    there_id: UUID
    new_id: UUID
    reason: str


class FigureChannelOut(FromAttributes):
    channel: int
    material: str | None
    colour_name: str | None
    colour_hex: str | None
    grams: Grams | None


class FigureSetOut(FromAttributes):
    """One set of figures of a plate, whether it counts or not."""

    summary: FigureSummaryOut
    channels: list[FigureChannelOut]
    not_used: list[int]
    total_grams: Grams | None
    duration_s: Seconds | None
    state_of_grams: EstimateState
    verdict: EstimateVerdictOut
    shape_not_checked: bool
    grams_include_waste: bool | None
    colour_change_waste: Literal["probably_missing"] | None
    conflicts: list[EstimateConflictOut]
    is_confirmed: bool
    asks_shape: bool
    more_file_ids: list[UUID]
    # Send it back with a confirmation; for several plates the keys joined with a dot.
    outcome_key: str


class ConfirmFiguresIn(BaseModel):
    outcome_key: Annotated[str, Field(min_length=1, max_length=20_000)]
    # Further sets of the same file that one tick confirms: "I sliced these 12 plates".
    also: Annotated[list[UUID], Field(max_length=499)] = []


class ShapeAnswerIn(BaseModel):
    answer: ShapeAnswer


class ProjectAnswerIn(BaseModel):
    new_file_id: UUID
    is_new_file: bool  # false: the project here stays


class ChooseValueIn(BaseModel):
    kind: Literal["plate_total", "duration"]
    origin: Literal["slice_results", "gcode", "filament_sum"]
