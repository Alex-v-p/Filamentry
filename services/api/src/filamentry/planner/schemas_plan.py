"""What every planner page shows of a plan: plates, spools, times, totals and reasons.

The page adds nothing up and orders nothing itself. Null is always unknown, or doesn't apply where
the field says so. Sentences come ready from the server (D5, "Written sentences"); codes get their
short words on the page.
"""

from datetime import date
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.imports.contracts import EstimateState
from filamentry.planner.plan_contracts import (
    BrokenRule,
    CauseCode,
    LeftOutBy,
    NightSwitches,
    PlanLeftOutReason,
    PlanState,
    RowStatus,
)


class SpoolInPlan(BaseModel):
    spool_id: UUID
    label: str
    code: str | None
    colour_hex: str | None


class PlateView(BaseModel):
    """One print of a plate, with what the page needs to name it."""

    run_id: UUID
    plate_id: UUID
    # Null: "Just print it".
    project_id: UUID | None
    project_name: str | None
    # Null: the plate is gone, or it is from an answer that was stored before this was kept.
    model_id: UUID | None = None
    # As the slicer wrote it, with the letter of the project in front when two use the same one.
    number: str | None
    name: str | None  # null: the plate doesn't exist any more
    part_names: list[str]
    copy_number: int
    has_copies: bool  # name the copy: the project has more prints of this plate
    try_number: int
    is_demo: bool


class TimesView(BaseModel):
    """Null: no clock times. ``…_tentative``: the page says "about"."""

    starts_at: UtcInstant | None
    ends_at: UtcInstant | None
    off_bed_at: UtcInstant | None
    start_is_tentative: bool
    end_is_tentative: bool


class PlannedLineView(BaseModel):
    """One colour of a print: its spool, slot and grams."""

    channel: int
    material: str | None
    colour_name: str | None
    colour_hex: str | None
    spool: SpoolInPlan | None
    slot: int | None
    takes_out: SpoolInPlan | None
    slot_is_loaded: bool  # nothing to do at this slot
    # Look first: the app doesn't know what is in it.
    slot_is_unknown: bool
    estimate_g: Grams | None
    reserved_g: Grams | None  # null: nothing is reserved. See ``needed_g``
    needed_g: Grams | None  # with the spare
    estimate_state: EstimateState | None
    grams_unknown: bool  # printed, and "Don't know yet": what was reserved stays held


class LeftOutView(BaseModel):
    by: LeftOutBy
    reason: PlanLeftOutReason | None  # null: you left it out
    channel: int | None
    material: str | None
    colour_name: str | None
    spool: SpoolInPlan | None
    needed_g: Grams | None
    short_g: Grams | None
    at_least: bool
    # The plate whose fit check it waits for.
    waits_for: PlateView | None
    # The print outside the plan that uses the spool.
    in_use_by: str | None


class PlanRowView(BaseModel):
    """A row of "Plates in order"."""

    plate: PlateView
    place: int | None  # null: left out
    status: RowStatus
    progress_pct: float | None  # only while it prints
    good_pieces: int | None
    pieces: int | None
    lines: list[PlannedLineView]
    duration_s: Seconds | None
    times: TimesView
    left_out: LeftOutView | None
    # Several colours from a plain .gcode: colour-change waste isn't in the grams.
    waste_missing: bool
    # "Shape not checked": the owner confirmed figures of a file without the plate's shape.
    shape_not_checked: bool
    is_placeholder: bool  # the repeat holds its old grams until the new slice is there
    is_pinned: bool
    is_optional: bool
    overnight: str  # as_rules, always or never
    waits_for_fit_of: PlateView | None
    attempt_id: UUID | None
    # In the accepted plan, printing or printed: what the menu of the row goes by.
    is_in_accepted_plan: bool
    has_started: bool


class TotalsView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    plates_planned: int
    plates_total: int
    reserved_g: Grams
    print_s: Seconds | None
    swap_s: Seconds | None
    waiting_s: Seconds | None
    visits: int | None
    night_ends: int | None
    spool_loads: int | None
    last_print_ends_at: UtcInstant | None
    off_bed_at: UtcInstant | None
    fastest_ends_at: UtcInstant | None
    fastest_visits: int | None


class SpanView(BaseModel):
    from_at: UtcInstant
    until_at: UtcInstant


class DayView(BaseModel):
    """One row of the timeline: a local day, of 23 or 25 hours when the clock changes."""

    day: date
    starts_at: UtcInstant
    ends_at: UtcInstant
    swap_hours: list[SpanView]
    asleep: list[SpanView]


class VisitStepView(BaseModel):
    at: UtcInstant
    is_tentative: bool
    takes_off: PlateView | None
    starts: PlateView | None
    lines: list[PlannedLineView]  # of the plate that starts: what to load
    checks_fit_of: PlateView | None


class VisitView(BaseModel):
    window_start_at: UtcInstant
    window_end_at: UtcInstant
    is_tentative: bool
    steps: list[VisitStepView]


class NightSwitchesView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    prints_may_run_overnight: bool
    avoid_night_ends: bool
    exception_plate_ids: list[UUID] = []

    def to_switches(self) -> NightSwitches:
        return NightSwitches(
            self.prints_may_run_overnight, self.avoid_night_ends, tuple(self.exception_plate_ids)
        )


class CauseView(BaseModel):
    code: CauseCode
    facts: dict[str, Any]


class MoveView(BaseModel):
    """A plate whose start, place or spool differs from the plan it is compared with."""

    plate: PlateView
    place_before: int | None  # null: it wasn't in that plan
    place_now: int | None
    starts_before_at: UtcInstant | None
    starts_now_at: UtcInstant | None
    spools_before: list[SpoolInPlan]
    spools_now: list[SpoolInPlan]


class BrokenRuleView(BaseModel):
    """The must rule on time that can't be kept, always with the plate and the numbers."""

    rule: BrokenRule
    plate: PlateView
    needed_s: Seconds | None
    available_s: Seconds | None
    deadline_at: UtcInstant | None
    earliest_at: UtcInstant | None
    earliest_is_proven: bool
    place: int | None  # of the pin
    possible_place: int | None
    # Of a deadline: the plate that makes it reachable when it is left out, tried by the planner.
    # Null: no single plate does, so none is offered.
    leave_out: PlateView | None = None


class PlanSummaryView(BaseModel):
    """A line in "Earlier versions", and the link to a proposal."""

    plan_id: UUID
    number: int | None  # null: never accepted
    title: str
    state: PlanState
    made_at: UtcInstant
    accepted_at: UtcInstant | None
    closed_at: UtcInstant | None
    totals: TotalsView
    is_demo: bool
