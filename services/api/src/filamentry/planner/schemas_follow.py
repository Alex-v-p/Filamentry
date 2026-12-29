"""Requests and answers of the accepted plan while it runs: the page, plates, risk and marks."""

from enum import StrEnum
from typing import Any, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.planner.plan_contracts import EndKnownFrom, MissedVisitAnswer
from filamentry.planner.schemas_calculate import PlateShortageView, SmallestChangeView
from filamentry.planner.schemas_plan import (
    DayView,
    PlannedLineView,
    PlanRowView,
    PlanSummaryView,
    PlateView,
    SpoolInPlan,
    TotalsView,
    VisitView,
)

# --- The planner page -----------------------------------------------------------------------------


class PlannerPageState(StrEnum):
    FIRST_USE = "first_use"  # no open project
    NOTHING_PLANNED = "nothing_planned"  # open projects, and no accepted plan
    PLAN = "plan"
    FINISHED = "finished"  # the last plan, until a new one is accepted


class HeadlineCode(StrEnum):
    """The first that applies, in this order (D5, "Headline")."""

    START_NOW = "start_now"
    CHECK_BED = "check_bed"
    TAKE_IT_OFF = "take_it_off"
    BE_BACK_TODAY = "be_back_today"
    BE_BACK_LATER = "be_back_later"
    ADD_SLICE = "add_slice"  # the repeat is next, and its new slice isn't there
    NO_CLOCK_TIMES = "no_clock_times"
    ALL_PRINTED = "all_printed"


class HeadlineView(BaseModel):
    code: HeadlineCode
    at: UtcInstant | None
    is_tentative: bool
    starts: PlateView | None
    takes_off: PlateView | None
    # The latest arrival that moves neither the next visit nor the end. Null: no such moment is
    # known. ``be_on_time``: there are less than 5 minutes.
    latest_arrival_at: UtcInstant | None
    be_on_time: bool
    # The next plate has no spool for a second try, and the owner didn't answer that yet.
    risky_plate: PlateView | None
    takes_off_name: str | None = None  # The print on the bed if it has no plate in the plan.


class PanelCode(StrEnum):
    """The one panel above the headline, the first that applies (D5, "Panels")."""

    PRINT_FAILED = "print_failed"  # K24.18
    GRAMS_MISSING = "grams_missing"  # K24.30
    END_UNKNOWN = "end_unknown"  # K24.13
    PRINT_OUTSIDE = "print_outside"  # K24.14
    PRINT_OUTSIDE_LINKED = "print_outside_linked"  # K24.32
    AWAY = "away"  # K24.9
    RULE_BROKEN = "rule_broken"  # K24.26
    CHANGE_AFTER_WEIGHING = "change_after_weighing"  # K24.6
    PRINT_UNLINKED = "print_unlinked"  # K24.46
    NEW_REVISION = "new_revision"  # K24.20
    ESTIMATE_NOT_CURRENT = "estimate_not_current"  # K24.47
    NEW_ESTIMATE = "new_estimate"  # K24.19
    WHICH_SPOOL = "which_spool"  # K24.39
    VISIT_MISSED = "visit_missed"  # K24.28
    DID_IT_START = "did_it_start"  # K24.41
    NEW_PLAN_READY = "new_plan_ready"
    DRAFT = "draft"  # K24.31
    FIGURES_TO_CONFIRM = "figures_to_confirm"  # K24.42
    NO_OLD_ESTIMATE = "no_old_estimate"  # K24.43
    ROOM_IN_PLAN = "room_in_plan"  # K24.29
    NOT_CONNECTED = "not_connected"  # K24.17
    REMINDER = "reminder"
    LATER_THAN_PLANNED = "later_than_planned"  # K24.15
    LONGER_PRINT = "longer_print"  # K24.16
    CLOCK_CHANGE = "clock_change"  # K24.21


class PanelView(BaseModel):
    code: PanelCode
    title: str
    sentences: list[str]
    plates: list[PlateView]
    spools: list[SpoolInPlan]
    attempt_id: UUID | None
    proposal_id: UUID | None
    planned_at: UtcInstant | None  # names the missed visit, for its answer
    ends_before_at: UtcInstant | None
    ends_now_at: UtcInstant | None
    # For "Accept change" without a proposal. Null: no order solves it, or it isn't that panel.
    offer: str | None
    facts: dict[str, Any]


class RunningPrintView(BaseModel):
    attempt_id: UUID
    plate: PlateView | None  # null: it isn't a plate of the plan
    name: str | None
    started_at: UtcInstant | None
    ends_at: UtcInstant | None
    end_known_from: EndKnownFrom | None
    progress_pct: float | None


class FilamentToWeigh(BaseModel):
    """ "Weigh Black A and White": less than 20 g stays free there, or a print outside took some."""

    spools: list[SpoolInPlan]


class PlanSpoolView(BaseModel):
    spool: SpoolInPlan
    slot: int | None
    reserved_g: Grams  # for this plan
    free_g: Grams | None  # for new plates; null: unknown, see ``free_unknown_until``
    free_unknown_until: str | None
    left_after_g: Grams | None  # by estimate; null: it can't be told
    is_in_use_by: str | None
    waste_missing: bool


class RulesView(BaseModel):
    """The block "Your rules"."""

    prints_may_run_overnight: bool
    avoid_night_ends: bool
    fewer_loads: bool
    avoid_leftovers: bool
    finish_later_s: Seconds
    swap_time_s: Seconds
    first_project_name: str | None


class ToConfirmView(BaseModel):
    prints: int
    attempt_id: UUID | None  # with one print
    plate: PlateView | None
    # Worked out with the slicer's grams. Null: it can't be told.
    free_after_g: Grams | None
    spool: SpoolInPlan | None


class PlanProjectView(BaseModel):
    project_id: UUID
    name: str | None
    plates_done: int
    plates_total: int
    next_start_at: UtcInstant | None
    ends_at: UtcInstant | None
    end_is_tentative: bool
    is_first: bool


class PageView(BaseModel):
    """The planner page in one answer, on the clock of its source."""

    state: PlannerPageState
    now: UtcInstant
    is_demo: bool
    title: str
    plan: PlanSummaryView | None
    headline: HeadlineView | None
    panel: PanelView | None
    running: RunningPrintView | None
    open_proposal_id: UUID | None
    calculation_id: UUID | None  # one that is busy
    totals: TotalsView | None  # of now: what is still to print, swap and wait
    has_clock_times: bool
    days: list[DayView]
    visits: list[VisitView]
    projects: list[PlanProjectView]
    to_confirm: ToConfirmView | None
    spools: list[PlanSpoolView]
    to_weigh: FilamentToWeigh | None
    rules: RulesView
    open_fit_checks: int
    left_out: int
    draft_changes: int


# --- Plates in order ------------------------------------------------------------------------------


class PlannerPlateFilter(StrEnum):
    ALL = "all"
    TO_PRINT = "to_print"
    LEFT_OUT = "left_out"
    TO_CONFIRM = "to_confirm"
    FINISHED = "finished"


class PlateSort(StrEnum):
    PLAN = "plan"
    NUMBER = "number"
    LONGEST = "longest"
    MOST_FILAMENT = "most_filament"


class RowShortageView(BaseModel):
    """ "Black C is 2 g short", of a plate that is planned."""

    spool: SpoolInPlan
    short_g: Grams
    at_least: bool


class AcceptedRowView(PlanRowView):
    # With the status ``too_little_filament``. What a left-out plate misses is in ``left_out``.
    short: RowShortageView | None


class PlatesView(BaseModel):
    items: list[AcceptedRowView]
    total: int
    limit: int
    offset: int
    # Over the whole plan, whatever is searched.
    counts: dict[PlannerPlateFilter, int]


# --- A risky plate --------------------------------------------------------------------------------


class RiskView(BaseModel):
    """Before a plate that has no spool for a second try. ``plate`` null: there is no such plate."""

    plate: PlateView | None
    lines: list[PlannedLineView]
    starts_at: UtcInstant | None
    shortages: list[PlateShortageView]
    choices: list[SmallestChangeView]
    is_kept: bool  # "Keep the plan" was chosen


# --- Marks ----------------------------------------------------------------------------------------


class StartSpool(BaseModel):
    channel: int = Field(ge=1)
    spool_id: UUID


class MarkStarted(BaseModel):
    """Writes down a print that the owner started in OrcaSlicer. Nothing goes to a printer."""

    started_at: UtcInstant
    spools: list[StartSpool] = Field(min_length=1, max_length=32)


class StartSpoolView(BaseModel):
    channel: int
    spool: SpoolInPlan
    is_planned: bool
    slot: int | None


class StartFactsView(BaseModel):
    """What the form of "Mark as started" goes by."""

    plate: PlateView
    can_start: bool
    why_not: str | None  # a code, such as ``already_printing`` or ``waits_for_slice``
    busy_with: RunningPrintView | None
    earliest_at: UtcInstant | None  # the end of the print before it
    now: UtcInstant
    open_fit_check: PlateView | None  # only a warning
    spools: list[StartSpoolView]  # per colour the planned one first
    duration_s: Seconds | None


class MarkedView(BaseModel):
    attempt_id: UUID
    event_id: UUID


class LinkPrint(BaseModel):
    """ "It's one of my plates"."""

    run_id: UUID


class PrintEndsAt(BaseModel):
    """When a print ends, as the owner says. Null takes the answer away."""

    ends_at: UtcInstant | None


class NoteSaved(BaseModel):
    event_id: UUID | None  # for Undo. Null: it was answered already


class MissedVisit(BaseModel):
    planned_at: UtcInstant  # as in the panel: another visit by now is refused
    answer: MissedVisitAnswer


class KeepShortSpool(BaseModel):
    """ "Keep my plan" after a weighing."""

    weighed_at: UtcInstant | None  # as in the panel: another weighing by now is refused


class NewReminder(BaseModel):
    """ "Remind me after Frame": to weigh this spool once that print has ended.

    A plate of the plan is named by its planned print, also before it starts. Any other print, such
    as the label, by its attempt.
    """

    run_id: UUID | None = None
    attempt_id: UUID | None = None
    spool_id: UUID

    @model_validator(mode="after")
    def _names_one_print(self) -> Self:
        if (self.run_id is None) == (self.attempt_id is None):
            raise ValueError("Name one print: a planned one or one that was started.")

        return self


class ReminderView(BaseModel):
    """Setting one isn't written in the history (D9), so Undo takes away this reminder."""

    reminder_id: UUID
