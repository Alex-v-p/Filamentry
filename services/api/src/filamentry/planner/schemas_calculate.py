"""Requests and answers of calculating: proposals, previews, nights, start now and spools."""

from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.imports.contracts import EstimateState
from filamentry.planner.plan_contracts import (
    CalculationKind,
    CalculationOutcome,
    CalculationState,
    CauseCode,
    ChangedInput,
    NightChoice,
    PlanState,
)
from filamentry.planner.schemas import SettingsRequest
from filamentry.planner.schemas_draft import DraftChange
from filamentry.planner.schemas_plan import (
    BrokenRuleView,
    CauseView,
    DayView,
    LeftOutView,
    MoveView,
    NightSwitchesView,
    PlanRowView,
    PlateView,
    SpoolInPlan,
    TimesView,
    TotalsView,
    VisitView,
)

# --- One calculation ------------------------------------------------------------------------------


class CalculationRequest(BaseModel):
    """The accepted plan plus the whole draft is always what is calculated."""

    cause: CauseCode = CauseCode.CALCULATED_AGAIN
    # What the proposal is about: the added project, or the failed plate.
    project_id: UUID | None = None
    plate_id: UUID | None = None
    # "Calculate again" on this proposal: it keeps its night switches and what it is about.
    proposal_id: UUID | None = None
    # A column of "Fastest or quieter nights".
    night_switches: NightSwitchesView | None = None


class NoPlanView(BaseModel):
    """Why there is no plan at all. Too little filament never gives this."""

    broken: list[BrokenRuleView]


class NightPlanView(BaseModel):
    choice: NightChoice
    switches: NightSwitchesView
    is_accepted_plan: bool  # exactly your plan: "Keep this plan"
    totals: TotalsView | None  # null: this column can't be made, see ``no_plan``
    nights_printing: int | None
    exceptions: list[PlateView]  # they get "Always" with this plan
    days: list[DayView]
    rows: list[PlanRowView]
    no_plan: NoPlanView | None
    time_was_up: bool


class NightsView(BaseModel):
    headline: str  # "No finishes at night costs 2 h 49 min"
    plans: list[NightPlanView]


class CalculationView(BaseModel):
    """Asked every second while it is busy. The bar shows the time used, not how far it is."""

    calculation_id: UUID
    kind: CalculationKind
    state: CalculationState
    used_s: Seconds
    limit_s: Seconds
    # Only when it is done.
    outcome: CalculationOutcome | None
    proposal_id: UUID | None  # of a new plan
    is_proven: bool | None
    # The plan stays the same, and the changes in the draft were stored with it.
    draft_was_saved: bool
    no_plan: NoPlanView | None
    nights: NightsView | None
    replaced_by: UUID | None  # the newer calculation


# --- A proposal -----------------------------------------------------------------------------------


class ProposalLayout(StrEnum):
    """Which page a proposal gets, the first that applies (D5, "Which layout a proposal has")."""

    SPOOL_TOO_SMALL = "spool_too_small"  # K18
    NO_USABLE_SPOOL = "no_usable_spool"  # K62
    DOES_NOT_FIT = "does_not_fit"  # A19
    AFTER_FAILURE = "after_failure"  # Q13
    PROJECT_ADDED = "project_added"  # K34
    COMPARE = "compare"  # K10
    FIRST_PLAN = "first_plan"  # A18


class NoUsableSpool(StrEnum):
    """The cells of board K62."""

    NO_SPOOL_OF_COLOUR = "no_spool_of_colour"
    NOT_WEIGHED = "not_weighed"
    NO_SPOOLS = "no_spools"
    IN_USE = "in_use"
    ONLY_SAMPLE_SPOOLS = "only_sample_spools"


class ProposalNote(StrEnum):
    """The notes under the headline of a proposal."""

    SAVES_A_VISIT = "saves_a_visit"  # K24.10
    PARTLY_PLANNED = "partly_planned"  # K24.12
    SPOOLS_IN_USE = "spools_in_use"  # K24.37
    WASTE_MISSING = "waste_missing"  # K24.40
    NOT_PROVEN = "not_proven"  # "A plan that works, maybe not the best"
    FIGURES_NOT_CONFIRMED = "figures_not_confirmed"  # K24.42
    LATE = "late"  # after a deadline with "Plan it anyway"


class SmallestChangeKind(StrEnum):
    LEAVE_OUT = "leave_out"
    WEIGH_AGAIN = "weigh_again"
    ADD_SPOOL = "add_spool"
    SPLIT_PLATE = "split_plate"
    ALLOW_ONCE = "allow_once"
    MOVE_DEADLINE = "move_deadline"
    PRINT_REST_FIRST = "print_rest_first"
    OTHER_COLOUR = "other_colour"  # never said to fit: it needs new figures first


class SmallestChangeView(BaseModel):
    """One of at most three, each calculated for real. The first is the main button."""

    kind: SmallestChangeKind
    plates: list[PlateView]
    channel: int | None
    spool: SpoolInPlan | None
    colour_name: str | None
    minimum_g: Grams | None  # what the new or weighed spool must hold
    deadline_at: UtcInstant | None
    project_id: UUID | None
    # What the draft gets when the owner takes it. Empty: it is done elsewhere, such as weighing.
    changes: list[DraftChange]
    # Null: unknown until there are new figures.
    totals: TotalsView | None
    ends_later_s: int | None  # below 0: earlier
    plates_added: list[PlateView]


class PlateShortageView(BaseModel):
    """A line of "plate by plate" on a spool that falls short (A19, K18, K16)."""

    spool: SpoolInPlan
    available_g: Grams | None
    needed_g: Grams
    short_g: Grams | None
    at_least: bool
    plates: list[PlateView]


class ProposalProjectView(BaseModel):
    """The Projects block of a plan for several projects (K34)."""

    project_id: UUID
    name: str | None
    plates_planned: int
    plates_total: int
    next_start_at: UtcInstant | None
    last_print_ends_at: UtcInstant | None
    end_is_tentative: bool
    is_first: bool


class PrintedBeforeQuestion(BaseModel):
    """Asked once, at the first build of a model with several parts. Nothing is chosen for you."""

    project_id: UUID
    project_name: str | None
    revision_id: UUID
    part_name: str | None
    revision_label: str
    is_in_use: bool
    pieces: int  # without those that count elsewhere


class ProposalView(BaseModel):
    """A calculated plan that isn't accepted. It reserves nothing."""

    plan_id: UUID
    state: PlanState
    # The page of a proposal that was replaced goes to this one.
    newest_plan_id: UUID | None
    layout: ProposalLayout
    title: str
    cause: str  # the line under the title
    causes: list[CauseView]
    headline: str
    # Why plates move, one sentence per cause.
    why: list[str]
    made_at: UtcInstant
    # Sent back with Accept: what the owner saw.
    basis: str
    changed: list[ChangedInput]  # not empty: it can't be accepted any more (K24.4, K24.38)
    accepted_elsewhere: bool
    can_accept: bool
    has_accepted_plan: bool  # "Keep my plan", else "Not now"
    is_proven: bool
    is_demo: bool
    totals: TotalsView
    totals_before: TotalsView | None
    ends_later_s: int | None  # than the accepted plan, off the bed. Below 0: earlier
    late_s: Seconds | None
    rows: list[PlanRowView]
    days: list[DayView]
    visits: list[VisitView]
    rows_before: list[PlanRowView]
    days_before: list[DayView]
    moves: list[MoveView]
    projects: list[ProposalProjectView]  # empty with one project
    notes: list[ProposalNote]
    # What the proposal is about, in the layouts that are about one plate.
    about: PlateView | None
    about_left_out: LeftOutView | None
    no_usable_spool: NoUsableSpool | None
    shortages: list[PlateShortageView]
    smallest_changes: list[SmallestChangeView]
    night_switches: NightSwitchesView | None
    printed_before: list[PrintedBeforeQuestion]


# --- Previews -------------------------------------------------------------------------------------


class RulesPreview(BaseModel):
    """ "With these changes" on the rules page."""

    kind: Literal["rules"]
    settings: SettingsRequest
    always_overnight_plate_ids: list[UUID] = []


class DraftPreview(BaseModel):
    """A picker that isn't saved yet: a pin, a deadline, overnight or a spool."""

    kind: Literal["draft"]
    changes: list[DraftChange] = Field(min_length=1, max_length=200)


class FitPreview(BaseModel):
    """ "What then moves" after "Doesn't fit"."""

    kind: Literal["fit"]
    run_id: UUID
    part_ids: list[UUID] = Field(min_length=1)
    new_version_at: UtcInstant | None = None


type PreviewChange = Annotated[
    RulesPreview | DraftPreview | FitPreview, Field(discriminator="kind")
]


class PreviewRequest(BaseModel):
    change: PreviewChange


class PreviewView(BaseModel):
    """Nothing is stored. After 10 s without an answer ``took_too_long``, and nothing else."""

    took_too_long: bool
    is_same_as_accepted: bool
    # Names this plan and all it was calculated from, for "Accept change" without a proposal
    # (``AcceptChange``). Null: it can't be accepted.
    offer: str | None
    headline: str | None
    totals: TotalsView | None
    totals_before: TotalsView | None
    late_s: Seconds | None
    moves: list[MoveView]
    rows: list[PlanRowView]
    no_plan: NoPlanView | None
    # Plates that can never fit between two nights, each with an exception to offer.
    too_long_for_a_day: list[PlateView]
    longest_between_nights_s: Seconds | None


class NightsRequest(BaseModel):
    """The rules as they are on the page, saved or not. Null: the saved ones."""

    settings: SettingsRequest | None = None


# --- What can I start now -------------------------------------------------------------------------


class StartEffect(StrEnum):
    NEXT_IN_PLAN = "next_in_plan"
    NO_EFFECT = "no_effect"
    DELAYS_PLAN = "delays_plan"
    NO_PLAN = "no_plan"  # there is no accepted plan to compare with


class NotNow(StrEnum):
    """Why something can't start now, the first that applies."""

    SPOOL_NOT_LOADED = "spool_not_loaded"
    SPOOL_IN_USE = "spool_in_use"
    NO_ESTIMATE = "no_estimate"
    OLD_ESTIMATE = "old_estimate"
    NOT_CONFIRMED = "not_confirmed"
    WAITS_FOR_FIT = "waits_for_fit"
    TOO_LITTLE_FILAMENT = "too_little_filament"
    TOO_LONG = "too_long"


class StartNowRow(BaseModel):
    """A plate of a project, or a plate of a model in the library: then there is no ``run_id``."""

    run_id: UUID | None
    plate_id: UUID
    model_id: UUID
    name: str | None
    number: str | None
    project_name: str | None
    is_demo: bool
    duration_s: Seconds | None
    spools: list[SpoolInPlan]
    shape_not_checked: bool
    waste_missing: bool


class CanStartView(StartNowRow):
    times: TimesView
    effect: StartEffect
    delays_plan_s: Seconds | None
    plan_ends_before_at: UtcInstant | None
    plan_ends_now_at: UtcInstant | None
    left_after_g: Grams | None  # on the spool it leaves with the least


class CannotStartView(StartNowRow):
    reason: NotNow
    spool: SpoolInPlan | None
    in_use_by: str | None
    short_g: Grams | None
    ends_at: UtcInstant | None


class StartNowView(BaseModel):
    end_is_unknown: bool  # ask when the running print ends first; the lists are empty then
    free_at: UtcInstant | None  # when the printer is free
    first_start_at: UtcInstant | None
    back_at: UtcInstant
    fits: list[CanStartView]
    fits_total: int
    does_not_fit: list[CannotStartView]
    does_not_fit_total: int
    without_sample_spools: int


# --- Choosing a spool -----------------------------------------------------------------------------


class SpoolChoiceVerdict(StrEnum):
    FITS = "fits"
    TOO_LITTLE = "too_little"
    IN_USE = "in_use"
    NOT_WEIGHED = "not_weighed"
    OTHER_COLOUR = "other_colour"  # needs the owner's OK and new figures
    OTHER_MATERIAL = "other_material"  # needs the OK and a new sliced file


class SpoolChoiceView(BaseModel):
    spool: SpoolInPlan
    material: str | None
    colour_name: str | None
    brand: str | None
    family: str | None
    finish: str | None
    slot: int | None  # where it is loaded
    is_planned: bool
    is_chosen: bool
    verdict: SpoolChoiceVerdict
    free_g: Grams | None  # null: unknown, see ``free_unknown_until``
    free_unknown_until: str | None
    needed_g: Grams | None
    short_g: Grams | None
    left_after_g: Grams | None
    waste_missing: bool
    in_use_by: str | None


class SpoolGroupView(BaseModel):
    """One group per colour: a plate in two colours has two."""

    channel: int
    material: str | None
    colour_name: str | None
    colour_hex: str | None
    estimate_state: EstimateState | None
    choices: list[SpoolChoiceView]


class SpoolChoicesView(BaseModel):
    plates: list[PlateView]
    groups: list[SpoolGroupView]
    # For several plates: none can hold them together.
    none_holds_all: bool
    without_sample_spools: int
