""" "Print again" and "Plan a print" (D2). Codes and values only; the page makes the words."""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from filamentry.catalogue.schemas_model import PrintButton
from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.core.text import StorableText
from filamentry.imports.contracts import EstimateState
from filamentry.imports.figure_schemas import FigureSetOut
from filamentry.imports.schemas_model_page import FilesToPrint
from filamentry.planner.contracts import PlanTimes, SpoolRef
from filamentry.planner.print_check import CheckedLine, LineOptions, SmallestChange

MOST_COPIES = 99
MOST_LINES = 16
MOST_PLATES = 500

TypedGrams = Annotated[
    Decimal, Field(gt=0, le=Decimal("9999.99"), decimal_places=2, allow_inf_nan=False)
]
TypedSeconds = Annotated[int, Field(ge=60, le=999 * 3600)]
FilamentName = Annotated[StorableText, Field(max_length=60)]


# --- What the owner chose and typed ---------------------------------------------------------------


class LineWish(BaseModel):
    """One colour of one plate. A line that is left out goes as the app proposes."""

    plate_id: UUID | None = None  # null: the model has no plate yet
    channel: Annotated[int, Field(ge=1, le=64)]
    spool_id: UUID | None = None
    # "Use white": the OK for another colour or material than the plate was sliced in.
    is_approved: bool = False
    # Typed. Null with ``is_typed``: the owner made the field empty, so it is unknown.
    is_typed: bool = False
    grams: TypedGrams | None = None
    not_used: bool = False
    material: FilamentName | None = None
    colour_name: FilamentName | None = None
    colour_hex: Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")] | None = None

    @model_validator(mode="after")
    def _one_answer(self) -> Self:
        if self.not_used and self.grams is not None:
            raise ValueError("A colour with grams is used.")

        if not self.is_typed and (self.not_used or self.grams is not None):
            raise ValueError("Say that these figures were typed.")

        return self


class PlateTime(BaseModel):
    plate_id: UUID | None = None
    duration_s: TypedSeconds | None  # null: the owner made the fields empty


class PrintWish(BaseModel):
    """Everything that is chosen in the drawer. Nothing of it is stored."""

    revision_id: UUID | None = None  # null: the one in use
    plate_ids: Annotated[list[UUID], Field(min_length=1, max_length=MOST_PLATES)] | None = None
    copies: Annotated[int, Field(ge=1, le=MOST_COPIES)] = 1  # sets of the ticked plates
    file_id: UUID | None = None  # only when chosen under "Change"
    lines: Annotated[list[LineWish], Field(max_length=MOST_PLATES * MOST_LINES)] = []
    times: Annotated[list[PlateTime], Field(max_length=MOST_PLATES)] = []

    @model_validator(mode="after")
    def _each_once(self) -> Self:
        places = [(line.plate_id, line.channel) for line in self.lines]
        timed = [one.plate_id for one in self.times]

        if len(set(places)) != len(places) or len(set(timed)) != len(timed):
            raise ValueError("Name each colour and each plate once.")

        for plate_id in {line.plate_id for line in self.lines}:
            of_plate = [line for line in self.lines if line.plate_id == plate_id]

            if len(of_plate) > MOST_LINES:
                raise ValueError(f"At most {MOST_LINES} filaments.")

            if all(line.not_used for line in of_plate):
                raise ValueError("A plate needs at least one colour.")

        return self


# --- The answer -----------------------------------------------------------------------------------


class GramsFrom(StrEnum):
    SLICER = "slicer"
    ENTERED = "entered"
    LAST_PRINT = "last_print"


class PrintLine(BaseModel):
    """One colour of a plate for one copy."""

    channel: int
    material: str | None
    colour_name: str | None
    colour_hex: str | None
    grams: Grams | None  # null: unknown, or the figures don't count
    grams_from: GramsFrom | None


class PrintPlate(BaseModel):
    plate_id: UUID | None  # null: the model has no plate yet
    name: str | None
    number: str | None
    is_ticked: bool
    lines: list[PrintLine]
    duration_s: Seconds | None
    duration_from: GramsFrom | None
    # The set of figures that this print goes by, also when it doesn't count, and the others.
    figures: FigureSetOut | None
    beside: list[FigureSetOut]
    # The state of ``figures``. Null: there are none, or typed ones take their place.
    state: EstimateState | None
    waste_missing: bool


class LastGoodPrint(BaseModel):
    """What the last good print of this revision used. Only text when ``is_filled_in`` is false:
    the plate changed since, or nobody knows which plate it was."""

    attempt_id: UUID | None
    finished_at: UtcInstant | None
    grams: Grams | None
    copies: int | None
    material: str | None
    colour_name: str | None
    is_filled_in: bool


class FilamentKind(StrEnum):
    COLOUR = "colour"
    MATERIAL = "material"  # its figures can only come from a sliced file


class FilamentQuestion(BaseModel):
    """ "Print it in white?" for one line. Until the OK the old figures still show."""

    plate_id: UUID | None
    channel: int
    kind: FilamentKind
    spool: SpoolRef
    from_material: str | None
    from_colour: str | None
    to_material: str | None
    to_colour: str | None
    is_approved: bool
    # The grams that were for the old filament: text above the fields, never a value of one.
    old_grams: Grams | None


class NeedCode(StrEnum):
    """What is still missing, in the order of the page."""

    USE_REVISION = "use_revision"  # another revision is in use; only that one can be planned
    APPROVE_FILAMENT = "approve_filament"
    SLICE_FOR_MATERIAL = "slice_for_material"
    NEW_ESTIMATE = "new_estimate"  # the figures are old or couldn't be compared
    CONFIRM_ESTIMATE = "confirm_estimate"
    # The file under "Change" has other figures than the ones in use, and a plan goes by those.
    FIGURES_NOT_IN_USE = "figures_not_in_use"
    CHOOSE_SPOOL = "choose_spool"
    SPOOL_GONE = "spool_gone"
    SPOOL_NEVER_WEIGHED = "spool_never_weighed"
    SPOOL_IN_USE = "spool_in_use"
    SPOOL_TOO_LIGHT = "spool_too_light"
    NO_SUCH_SPOOL = "no_such_spool"
    CHECK_RAN_OUT = "check_ran_out"
    GRAMS = "grams"
    PRINT_TIME = "print_time"


class Need(BaseModel):
    code: NeedCode
    plate_id: UUID | None = None
    channel: int | None = None
    spool: SpoolRef | None = None
    short_g: Grams | None = None
    better_spool: SpoolRef | None = None


class SinceRow(StrEnum):
    REVISION = "revision"
    FILE = "file"
    NOZZLE = "nozzle"
    SETTINGS = "settings"
    MATERIAL = "material"
    SPOOL = "spool"
    SLOT = "slot"


class SinceState(StrEnum):
    SAME = "same"
    CHANGED = "changed"
    NEW = "new"
    UNKNOWN = "unknown"


class SinceFact(BaseModel):
    row: SinceRow
    state: SinceState
    before: str | None = None
    now: str | None = None


class SinceThePrint(BaseModel):
    """ "Since the print that fit", or since the last good print when no fit names one."""

    attempt_id: UUID | None
    is_print_that_fit: bool
    finished_at: UtcInstant | None
    facts: list[SinceFact]  # in the order same, changed, new, unknown


class RevisionChoice(BaseModel):
    revision_id: UUID
    label: str
    is_in_use: bool


class PrintAgain(BaseModel):
    # Send it back with "Add to plan". Another one by then: something changed, and nothing is added.
    basis: str
    # The same for "Save figures": only what belongs to the plates and their figures.
    figures_basis: str
    button: PrintButton | None
    revision: RevisionChoice
    revisions: list[RevisionChoice]
    copies: int
    files: FilesToPrint
    plates: list[PrintPlate]
    last_print: LastGoodPrint | None
    lines: list[CheckedLine]  # of the ticked plates
    spool_choices: list[LineOptions]
    questions: list[FilamentQuestion]
    changes: list[SmallestChange]
    copies_fitting: int | None
    plates_fitting: list[UUID]
    add_spool_g: Grams | None
    has_only_sample_spools: bool
    since: SinceThePrint | None
    still_needed: list[Need]
    can_add: bool
    times: PlanTimes | None  # null: a print time is missing
    # An open project of this model waits or is planned. Adding once more stays possible.
    is_in_plan: bool


# --- Saving ---------------------------------------------------------------------------------------


class AddToPlan(BaseModel):
    wish: PrintWish
    basis: Annotated[str, Field(min_length=1, max_length=100)]


class AddedToPlan(BaseModel):
    project_id: UUID
    run_ids: list[UUID]


class SaveFigures(BaseModel):
    wish: PrintWish
    figures_basis: Annotated[str, Field(min_length=1, max_length=100)]


class SavedFigures(BaseModel):
    plate_ids: list[UUID]
    # For Undo, by ``POST /imports/figure-events/{event_id}/undo``. A plate that was made for these
    # figures has none.
    event_ids: list[UUID]
