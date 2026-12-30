"""What other modules may know about the planner.

What a model needs and whether it fits, and the owner's hours and planning settings.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from filamentry.activity.contracts import ActorType
from filamentry.core.quantities import Grams, UtcInstant
from filamentry.imports.contracts import EstimateState, FilamentChoice
from filamentry.printer.contracts import PrintEnd
from filamentry.spools.contracts import SlotKind

# --- What a model needs ---------------------------------------------------------------------------


class GramsSource(StrEnum):
    """Where the grams of a plate come from, the best one first."""

    SLICER = "slicer"
    ENTERED = "entered"
    # What the last Good print used, divided by its copies. This isn't an estimate.
    LAST_PRINT = "last_print"


@dataclass(frozen=True)
class PlateRef:
    plate_id: UUID
    name: str
    number: str  # as the slicer wrote it, leading zeros included


@dataclass(frozen=True)
class PartRef:
    part_id: UUID
    name: str | None


@dataclass(frozen=True)
class ShortPart:
    """A needed part whose plates hold fewer pieces than one model needs."""

    part_id: UUID
    name: str | None  # None for a model with only one part
    pieces_held: int  # on all plates together, each as often as it is printed
    pieces_needed: int


@dataclass(frozen=True)
class FilamentNeed:
    """One filament of a plate, without the spare. None: nobody knows."""

    channel: int
    material: str | None
    # Compared by name; a file with only a colour code has the name of the nearest swatch.
    colour_name: str | None
    colour_hex: str | None
    grams: Grams | None


@dataclass(frozen=True)
class PlateNeed:
    """One plate of a model. ``filaments`` leaves out those with a known 0 g.

    Its figures are those of one print of it.
    """

    # None: the grams of the last print, of which no plate is known.
    plate: PlateRef | None
    # It holds optional parts only.
    is_optional: bool
    # The parts of this model on it, as far as known.
    parts: tuple[PartRef, ...]
    filaments: tuple[FilamentNeed, ...]
    source: GramsSource | None  # None: there are no grams
    estimate_state: EstimateState | None  # None: there is no estimate
    # Two or more colours from a plain .gcode: colour-change waste is probably not in the grams.
    waste_missing: bool = False
    # How often it is printed for one model: three times when it holds one piece of a set of 3.
    times: int = 1

    @property
    def has_any_grams(self) -> bool:
        return any(filament.grams is not None for filament in self.filaments)

    @property
    def total_g(self) -> Decimal | None:
        """None when a colour is unknown, or when the amounts may not be added up."""
        grams = [filament.grams for filament in self.filaments if filament.grams is not None]

        if self.waste_missing or not grams or len(grams) != len(self.filaments):
            return None

        return sum(grams, Decimal(0))


@dataclass(frozen=True)
class ModelNeeds:
    """The plates that print the revisions in use of one model."""

    model_id: UUID
    is_demo: bool
    has_file: bool
    plates: tuple[PlateNeed, ...]
    # Needed parts that are on none of these plates, or with too few pieces.
    parts_without_plate: int = 0
    # Those of them that are on a plate, in the order of the parts.
    short_parts: tuple[ShortPart, ...] = ()
    # Pieces of needed parts that no plate holds, so that no total counts them.
    pieces_not_counted: int = 0

    @property
    def parts_on_no_plate(self) -> int:
        """Needed parts without any figures. One with too few pieces has figures."""
        return self.parts_without_plate - len(self.short_parts)

    @property
    def needed_plates(self) -> tuple[PlateNeed, ...]:
        """Without the optional ones. A model of only optional plates needs them all."""
        needed = tuple(plate for plate in self.plates if not plate.is_optional)

        return needed or self.plates

    def only(self, plate: PlateNeed) -> ModelNeeds:
        """The same question about one print of one plate, or about one filament of it."""
        asked = replace(plate, is_optional=False, times=1)

        return replace(
            self,
            plates=(asked,),
            parts_without_plate=0,
            short_parts=(),
            pieces_not_counted=0,
            has_file=True,
        )


# --- "Fits filament on hand" ----------------------------------------------------------------------


class MaterialState(StrEnum):
    FITS = "fits"
    DOES_NOT_FIT = "does_not_fit"
    CANNOT_JUDGE = "cannot_judge"


class CannotJudgeCode(StrEnum):
    """Why nobody can tell. The first that applies, in the order of docs/design/D1.md."""

    NO_FILE = "no_file"
    NO_MATERIAL = "no_material"
    NO_COLOUR = "no_colour"
    OLD_ESTIMATE = "old_estimate"
    NOT_CONFIRMED = "not_confirmed"
    NO_ESTIMATE = "no_estimate"
    INCOMPLETE_ESTIMATE = "incomplete_estimate"
    # The plates hold some pieces of a part, and nobody knows which plate to print again.
    TOO_FEW_PIECES = "too_few_pieces"
    NEVER_WEIGHED = "never_weighed"
    SLOT_UNKNOWN = "slot_unknown"
    SPOOL_IN_USE = "spool_in_use"
    CHECK_RAN_OUT = "check_ran_out"


@dataclass(frozen=True)
class SpoolRef:
    spool_id: UUID
    label: str
    code: str | None


@dataclass(frozen=True)
class SlotRef:
    slot_kind: SlotKind
    channel: int | None


@dataclass(frozen=True)
class PrintRef:
    attempt_id: UUID
    name: str | None
    end: PrintEnd


@dataclass(frozen=True)
class CannotJudge:
    """Only the facts that belong to ``code`` are filled in."""

    code: CannotJudgeCode
    plate: PlateRef | None = None  # the first one it is about
    plates: int | None = None  # how many it is about
    material: str | None = None
    colour_name: str | None = None
    needed_g: Grams | None = None  # with the spare
    spool: SpoolRef | None = None
    # There is no other spool of this material and colour.
    is_only_spool: bool = False
    # The lowest unknown one. Of the kind ``unknown`` when the printer never said which it has.
    slot: SlotRef | None = None
    print: PrintRef | None = None
    # For too few pieces: of the first part that is short. The name is None with only one part.
    part_name: str | None = None
    pieces_held: int | None = None
    pieces_needed: int | None = None


@dataclass(frozen=True)
class SpoolLeft:
    """The spool with the least left after every plate, with the spare taken off."""

    spool: SpoolRef
    free_g: Grams
    needed_g: Grams  # what this model takes from it
    left_g: Grams


@dataclass(frozen=True)
class Shortfall:
    """The first plate that fails. ``spool`` None: there is no spool of this filament."""

    plate: PlateRef | None
    material: str | None
    colour_name: str | None
    needed_g: Grams  # what this plate takes of the filament, with the spare
    spool: SpoolRef | None = None
    short_g: Grams | None = None  # None without a spool, and when it took too long to work out
    # The spool holds less than the figure it was compared with, so more can be missing.
    at_least: bool = False
    # Which print of the plate falls short, from 1. None: the plate is printed once.
    copy: int | None = None


@dataclass(frozen=True)
class MaterialVerdict:
    """Whether one copy of a model can be printed with the spools there are."""

    model_id: UUID
    state: MaterialState
    # A plate that is printed three times for one model counts as three.
    plates_total: int
    # The different plates. 1 with ``plates_total`` 1: one plate, printed once.
    distinct_plates: int
    # How many plates fit together, optional ones too, with every spool and not only the loaded
    # ones. None: it can't be told for one of them.
    plates_fitting: int | None
    # "Fits without the nut holder": the optional parts that don't fit or can't be told.
    left_out_optional: tuple[PartRef, ...] = ()
    least_left: SpoolLeft | None = None
    shortfall: Shortfall | None = None
    # Only spools in the printer: another spool has enough, so change the slots.
    other_spool_has_enough: bool = False
    reason: CannotJudge | None = None
    colour_change_waste_missing: bool = False
    # Why the first optional plate was left out, with the plates that already fit.
    left_out_shortfall: Shortfall | None = None
    left_out_reason: CannotJudge | None = None


# --- The plan -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PlannedPlate:
    """A plate in the accepted plan that hasn't started."""

    planned_run_id: UUID
    plate_id: UUID
    starts_at: UtcInstant | None  # None: no clock times
    is_tentative: bool  # "about"
    reserved_g: Grams | None  # with the spare. None: not everything is held


@dataclass(frozen=True)
class UsedByPrint:
    """A print outside the plan that keeps spools of planned plates whole."""

    print: PrintRef
    spools: tuple[SpoolRef, ...]
    # Confirmed, and "Don't know yet" for these spools.
    is_confirmed: bool


@dataclass(frozen=True)
class PlanFacts:
    """What the accepted plan says about one model with a plate that hasn't started."""

    next_start_at: UtcInstant | None  # of the next one. None: no clock times
    has_started: bool  # an earlier plate of the model has
    is_tentative: bool = False
    is_demo: bool = False
    plates: tuple[PlannedPlate, ...] = ()  # in the order in which they print
    spools_in_use: tuple[UsedByPrint, ...] = ()


@dataclass(frozen=True)
class PieceFacts:
    """How far the newest build of a model with several parts is."""

    project_id: UUID
    is_finished: bool
    pieces_ready: int
    pieces_needed: int
    # Prints whose contents nobody knows. Their pieces are never counted as 0.
    plates_unknown: int
    times_built: int  # finished builds, "Built once"


# --- The plan of the demo data --------------------------------------------------------------------


@dataclass(frozen=True)
class SamplePlate:
    plate_id: UUID
    spool_id: UUID
    slot: int
    takes_out_spool_id: UUID | None


@dataclass(frozen=True)
class SamplePlan:
    model_id: UUID
    plates: tuple[SamplePlate, ...]  # in the order in which they print, each with one filament
    spool_loads: int
    accepted_at: datetime  # on the clock of the recording, like the next one
    bed_free_at: datetime  # the end of the print that is outside the plan


# --- The planning list ----------------------------------------------------------------------------


@dataclass(frozen=True)
class ChosenSpool:
    """The spool the owner chose for one colour of a plate."""

    plate_id: UUID
    channel: int
    spool_id: UUID
    # Counted from 1. None: for every set that has no spool of its own.
    set_number: int | None = None
    # The owner's OK for another colour or material than the plate has. It counts for this item.
    is_approved: bool = False


@dataclass(frozen=True)
class NewPlanItem:
    """What one "Add to plan" adds: these plates of a model with one part, this many times."""

    model_id: UUID
    plate_ids: tuple[UUID, ...]
    sets: int = 1
    spools: tuple[ChosenSpool, ...] = ()
    # The revision the page showed. None: the one in use.
    revision_id: UUID | None = None


@dataclass(frozen=True)
class PlanItemRef:
    project_id: UUID
    run_ids: tuple[UUID, ...]  # the prints that were added


class ItemRefusal(StrEnum):
    """Why the planning list can't be changed like this. The page has the words.

    About a plate, the context has ``plate_id`` and ``plate_name``.
    """

    MODEL_ARCHIVED = "model_archived"
    SEVERAL_PARTS = "several_parts"
    REVISION_NOT_IN_USE = "revision_not_in_use"
    PLATE_GONE = "plate_gone"
    TOO_MANY_COPIES = "too_many_copies"  # with ``most_sets``, how many can still be added

    NO_ESTIMATE = "no_estimate"
    OLD_ESTIMATE = "old_estimate"
    NOT_CONFIRMED = "not_confirmed"
    COULDNT_COMPARE = "couldnt_compare"
    INCOMPLETE_ESTIMATE = "incomplete_estimate"

    # A colour that nobody knows needs a spool of the owner's choice.
    SPOOL_NEEDED = "spool_needed"
    SPOOL_GONE = "spool_gone"
    SPOOL_USED_UP = "spool_used_up"
    # A sample print takes sample spools only, and any other print the owner's own.
    OTHER_KIND_OF_SPOOL = "other_kind_of_spool"
    FILAMENT_NOT_APPROVED = "filament_not_approved"
    # Approved, but no figures were made for that filament.
    NO_ESTIMATE_FOR_FILAMENT = "no_estimate_for_filament"

    # Taking a plate out of a project.
    HAS_PRINTS = "has_prints"
    ONLY_PLATE = "only_plate"

    # Stopping a project and opening it again. Another device can have been first.
    NOT_OPEN = "not_open"
    NOT_STOPPED = "not_stopped"
    MODEL_GONE = "model_gone"


class ProjectState(StrEnum):
    OPEN = "open"
    # By the owner. It can be opened again.
    STOPPED = "stopped"
    # By itself, once all needed pieces are ready.
    FINISHED = "finished"


class ProjectsShown(StrEnum):
    OPEN = "open"
    # Finished and stopped ones.
    FINISHED = "finished"


@dataclass(frozen=True)
class KeptPrint:
    """A print that stopping its project leaves alone: it runs, or waits to be confirmed."""

    plate_name: str | None  # else the name of the print. None: it has neither
    is_printing: bool


@dataclass(frozen=True)
class StopPreview:
    """What stopping a project does to its filament and prints."""

    version: int  # of the project, for the stop itself
    prints_freed: int  # planned prints whose filament comes free
    freed_g: Grams
    # Stays reserved for ``kept`` until those are confirmed.
    kept_g: Grams
    kept: tuple[KeptPrint, ...]
    has_prints: bool  # any print of it started, whatever became of it

    @property
    def can_undo(self) -> bool:
        """Later the grams can be in use by another plate."""
        return not self.has_prints and self.freed_g == 0


@dataclass(frozen=True)
class StoppedProject:
    version: int  # after stopping, for opening it again
    done: StopPreview


@dataclass(frozen=True)
class RemovedPlate:
    version: int
    event_id: UUID  # for Undo


@dataclass(frozen=True)
class PlannedSpool:
    """A chosen spool of one planned print. It is a wish: nothing is reserved."""

    channel: int
    spool_id: UUID
    # The filament the owner approved in place of the plate's own. None: it is the same one, or
    # the plate has no figures of its own and its figures are those for the filament of this spool.
    approved: FilamentChoice | None = None


@dataclass(frozen=True)
class ListedPrint:
    run_id: UUID
    copy_number: int
    is_demo: bool
    # No print of it has started yet.
    is_waiting: bool
    spools: tuple[PlannedSpool, ...]


@dataclass(frozen=True)
class ListedPlate:
    plate_id: UUID
    # None: the plate doesn't exist any more.
    name: str | None
    number: str | None
    prints: tuple[ListedPrint, ...]


@dataclass(frozen=True)
class ProjectProgress:
    """What goes on in a project now, also without a plan."""

    is_printing: bool = False  # also when its status isn't fresh
    has_print_to_confirm: bool = False
    # Reserved for a planned print, or in use by a print that isn't confirmed.
    holds_filament: bool = False


@dataclass(frozen=True)
class PlanItem:
    """A project: on the planning list while it is open."""

    project_id: UUID
    version: int
    model_id: UUID
    model_name: str | None  # None: the model doesn't exist any more
    sets: int
    added_at: UtcInstant
    state: ProjectState
    closed_at: UtcInstant | None  # when it was stopped or finished
    plates: tuple[ListedPlate, ...]
    progress: ProjectProgress = ProjectProgress()

    @property
    def prints_total(self) -> int:
        return sum(len(plate.prints) for plate in self.plates)

    @property
    def prints_waiting(self) -> int:
        return sum(one.is_waiting for plate in self.plates for one in plate.prints)


@dataclass(frozen=True)
class ModelInPlan:
    """Three facts about a model, apart: which of them stands in the way depends on the action."""

    # Its open projects, the oldest first, also when all their prints have started.
    open_project_ids: tuple[UUID, ...] = ()
    prints_waiting: int = 0  # in those projects, without a print yet
    is_planned: bool = False  # in the accepted plan
    # Any print of it runs, also one outside the plan and when its status isn't fresh.
    is_printing: bool = False


# --- The first moment to start --------------------------------------------------------------------


class TimesLimit(StrEnum):
    """Why there are no times, or not for every print."""

    NONE_WITHIN_7_DAYS = "none_within_7_days"
    NO_HOURS = "no_hours"
    # A print runs and nobody knows when it ends.
    END_UNKNOWN = "end_unknown"


@dataclass(frozen=True)
class PrintTimes:
    copy: int  # from 1
    plate: int  # the place of the plate in the durations that were asked, from 0
    start_at: UtcInstant
    ends_at: UtcInstant
    # The first moment that you are there long enough to take it off. None: not in sight.
    take_off_at: UtcInstant | None


@dataclass(frozen=True)
class PlanTimes:
    # In the order of printing. With a limit it stops where that began.
    prints: tuple[PrintTimes, ...] = ()
    limited: TimesLimit | None = None


# --- Hours, dates, planning and filament values ---------------------------------------------------
#
# One record ("Behaviour: settings" in docs/design/D9.md). Times are local wall-clock times as
# "HH:MM", without a zone: they are read in the time zone of the app.


class HoursOwner(StrEnum):
    OWNER = "owner"
    # The sample hours of the demo data, which leave with it.
    DEMO = "demo"


@dataclass(frozen=True)
class HourLine:
    """An end at or before the start is on the next day. "24:00" is midnight, only as an end."""

    start: str
    end: str


@dataclass(frozen=True)
class PlannerValues:
    """Everything that one save of the settings sets."""

    # None: never set, for both at once. Empty: set, with no hours on those days.
    weekday_hours: tuple[HourLine, ...] | None
    weekend_hours: tuple[HourLine, ...] | None
    sleep_hours: HourLine
    prints_may_run_overnight: bool
    avoid_night_ends: bool
    fewer_loads: bool
    avoid_leftovers: bool
    finish_later_s: int
    swap_time_s: int
    # Spare filament: estimate x (1 + percent / 100) + grams.
    extra_percent: Decimal
    extra_g: Grams
    weigh_old_after_days: int


@dataclass(frozen=True)
class PlannerSettings(PlannerValues):
    version: int
    hours_owner: HoursOwner | None  # None: nobody has set any hours
    updated_at: datetime | None = None  # None: never saved
    updated_by: ActorType | None = None


class DateKind(StrEnum):
    AWAY = "away"
    HOME = "home"


@dataclass(frozen=True)
class DateValues:
    """Away: from the first day and time to the last day and time, without a break.

    Home at other times: every day from the first to the last one has these hours, which replace
    the weekly ones that start on that day.
    """

    kind: DateKind
    first_day: date
    from_time: str
    last_day: date
    until_time: str


@dataclass(frozen=True)
class PlannerDate(DateValues):
    id: UUID
    is_demo: bool
    version: int


@dataclass(frozen=True)
class SampleHoursLoaded:
    """What loading the demo data left alone, to tell the owner what was different."""

    own_hours_kept: bool
    dates_skipped: int


@dataclass(frozen=True)
class DemoHours:
    has_sample_hours: bool
    sample_dates: int
    has_own_hours: bool


class UndoObstacle(StrEnum):
    """Why hours or dates can't come back, besides having changed since (D9, "Undo").

    It is the ``reason`` of a ``cannot_be_undone`` refusal. The page has the words.
    """

    NO_SWAP_TIME_LEFT = "no_swap_time_left"
    IN_SLEEP_HOURS = "in_sleep_hours"
    # With ``day``, 0 is Monday: the sleep hours that would come back cover the swap hours of it.
    SWAP_HOURS_IN_SLEEP = "swap_hours_in_sleep"
    OVERLAPS_OTHER_HOURS = "overlaps_other_hours"
    # With ``date``: the day at home.
    OVERLAPS_DAY_AT_HOME = "overlaps_day_at_home"


@dataclass(frozen=True)
class PlannerUndo:
    event_id: UUID | None  # None for a preview
    # What it does to the values, in the form of ``ActivityEvent.changes``, and in words. This can
    # differ from the entry: sample hours that are gone become "not set".
    changes: dict[str, Any]
    detail: str
    # Hours before were the sample hours, which are gone: they become "not set".
    sample_hours_removed: bool = False
    # The dates before were sample dates, which are gone: they don't come back.
    sample_dates_removed: bool = False
