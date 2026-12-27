"""One change in the draft, as the pages send it and get it back.

Per field the last change counts. ``field_of`` names that field; what is stored is the body itself.
Not in the draft: rules, estimates, "Keep it left out" and more copies through "Add models".
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.quantities import UtcInstant
from filamentry.planner.plan_contracts import DraftKind, draft_field

Copies = Annotated[int, Field(ge=1, le=99)]


class _PlateChange(BaseModel):
    """About a plate of a project, for all its copies."""

    project_id: UUID
    plate_id: UUID


class CopiesChange(_PlateChange):
    kind: Literal[DraftKind.COPIES]
    copies: Copies  # in total, printed ones included


class NeededChange(_PlateChange):
    kind: Literal[DraftKind.NEEDED]
    is_optional: bool


class AfterChange(_PlateChange):
    """ "Prints after": all the plates it is printed after."""

    kind: Literal[DraftKind.AFTER]
    after_plate_ids: list[UUID]


class FitCheckChange(_PlateChange):
    """The plates that wait until the owner has checked this one. Empty: no check."""

    kind: Literal[DraftKind.FIT_CHECK]
    waiting_plate_ids: list[UUID]


class OvernightChange(_PlateChange):
    kind: Literal[DraftKind.OVERNIGHT]
    overnight: Literal["as_rules", "always", "never"]


class FilamentChange(_PlateChange):
    """The must rule of one colour. Nothing filled in: any spool of the plate's own filament."""

    kind: Literal[DraftKind.FILAMENT]
    channel: int = Field(ge=1)
    always_spool_id: UUID | None = None
    # Or the same as this spool, in one or more of these.
    like_spool_id: UUID | None = None
    same: list[Literal["brand", "family", "finish"]] = []


class RemovedChange(_PlateChange):
    """ "Remove from this plan": out of the project, and the plates that waited go on."""

    kind: Literal[DraftKind.REMOVED]
    is_removed: bool


class PrintAgainChange(_PlateChange):
    kind: Literal[DraftKind.PRINT_AGAIN]
    times: int = Field(ge=0, le=99)  # 0: not again


class PinChange(BaseModel):
    kind: Literal[DraftKind.PIN]
    run_id: UUID
    place: int | None = Field(ge=1)  # null: no pin


class SpoolChange(BaseModel):
    kind: Literal[DraftKind.SPOOL]
    run_id: UUID
    channel: int = Field(ge=1)
    spool_id: UUID | None  # null: the planner chooses


class ApprovalChange(BaseModel):
    """Another colour or material, for this planned print only. ``estimate_id`` null: the figures
    aren't there yet, so nothing can be calculated with it."""

    kind: Literal[DraftKind.APPROVAL]
    run_id: UUID
    channel: int = Field(ge=1)
    is_approved: bool
    material: str | None = None
    colour_name: str | None = None
    estimate_id: UUID | None = None


class LeftOutChange(BaseModel):
    kind: Literal[DraftKind.LEFT_OUT]
    run_id: UUID
    is_left_out: bool


class DeadlineChange(BaseModel):
    kind: Literal[DraftKind.DEADLINE]
    project_id: UUID
    deadline_at: UtcInstant | None  # null: no deadline
    when_late: Literal["plan_anyway", "do_not_plan"] = "plan_anyway"


class AcceptedFilament(BaseModel):
    material: str
    colour_name: str


class PartChoice(BaseModel):
    part_id: UUID
    is_included: bool
    # Null: as the part has it.
    accepted_filaments: list[AcceptedFilament] | None = None
    matching_group: str | None = Field(default=None, max_length=120)


class PartsChange(BaseModel):
    """ "Parts and colours" of a model with several parts."""

    kind: Literal[DraftKind.PARTS]
    project_id: UUID
    sets: Copies
    parts: list[PartChoice] = Field(min_length=1)


class ProjectFirstChange(BaseModel):
    kind: Literal[DraftKind.PROJECT_FIRST]
    project_id: UUID | None  # null: the planner mixes them


type DraftChange = Annotated[
    CopiesChange
    | NeededChange
    | AfterChange
    | FitCheckChange
    | OvernightChange
    | FilamentChange
    | RemovedChange
    | PrintAgainChange
    | PinChange
    | SpoolChange
    | ApprovalChange
    | LeftOutChange
    | DeadlineChange
    | PartsChange
    | ProjectFirstChange,
    Field(discriminator="kind"),
]


def field_of(change: DraftChange) -> str:
    """The field this change is about. A plate counts per project, so both name it."""
    match change:
        case FilamentChange():
            return draft_field(change.kind, change.project_id, change.plate_id, change.channel)
        case _PlateChange():
            return draft_field(change.kind, change.project_id, change.plate_id)
        case SpoolChange() | ApprovalChange():
            return draft_field(change.kind, change.run_id, change.channel)
        case PinChange() | LeftOutChange():
            return draft_field(change.kind, change.run_id)
        case DeadlineChange() | PartsChange():
            return draft_field(change.kind, change.project_id)
        case ProjectFirstChange():
            return draft_field(change.kind)
