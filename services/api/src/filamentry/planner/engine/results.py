"""What the planner engine answers. Import these names from ``types.py``.

Texts are left to the caller: reasons and blockers are codes with their numbers.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum


class PlanStatus(StrEnum):
    OPTIMAL = "optimal"  # every level is proven and every run is placed
    FEASIBLE = "feasible"  # a valid plan; a better one may exist, or runs lack data
    # No plan was found and none is proven impossible. The reason of the unplaced runs says why:
    # the budget ran out, the simple rules found nothing, or it lies beyond the horizon.
    TIMED_OUT = "timed_out"
    INFEASIBLE = "infeasible"  # proven; ``blockers`` says why, ``planned`` holds what does fit


class Level(StrEnum):
    """The ranking, most important first."""

    SOFT_DEADLINES = "soft_deadlines"  # seconds late, added up over the deadlines
    NIGHT_FINISHES = "night_finishes"
    FASTEST_FINISH = "fastest_finish"
    VISITS = "visits"
    FINISH = "finish"
    SPOOL_LOADS = "spool_loads"
    UNUSABLE_LEFTOVERS = "unusable_leftovers"


@dataclass(frozen=True)
class LevelResult:
    """``proven``: no valid plan does better here without doing worse on a level above it."""

    level: Level
    value: int | Decimal | datetime | None
    proven: bool


# --- The plan ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SpoolUse:
    spool_id: str
    slot: int
    reserved_g: Decimal  # with margin: what accepting the plan holds
    estimate_g: Decimal  # without margin: what the print should use
    expected_leftover_g: Decimal  # on this spool after this run, without margin


@dataclass(frozen=True)
class PlannedChannel:
    """More than one use means the print continues on the next spool, in this order."""

    channel: int
    uses: tuple[SpoolUse, ...]


@dataclass(frozen=True)
class SlotLoad:
    slot: int
    spool_id: str
    replaces: str | None  # None: the slot was empty or its content is not known


@dataclass(frozen=True)
class PlannedRun:
    """Times are None when a running print has no known end. The order still counts then."""

    run_id: str
    printer_id: str
    position: int  # 1-based, per printer
    channels: tuple[PlannedChannel, ...]
    loads: tuple[SlotLoad, ...]
    loading_start_at: datetime | None
    start_at: datetime | None
    finish_at: datetime | None  # the print ends; it can still wait on the bed
    removal_start_at: datetime | None
    removal_end_at: datetime | None
    # Pending fit gates this run waits for, directly or through another run.
    tentative_gate_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class Removal:
    """Taking the job that is on the bed now off the printer."""

    run_id: str
    printer_id: str
    start_at: datetime
    end_at: datetime


@dataclass(frozen=True)
class Visit:
    """One operator window in which something is started, handled or finally removed."""

    window_start_at: datetime
    window_end_at: datetime
    first_action_at: datetime
    last_action_at: datetime
    removes: tuple[str, ...]
    starts: tuple[str, ...]
    loads: tuple[SlotLoad, ...]


@dataclass(frozen=True)
class SpoolOutcome:
    spool_id: str
    available_g: Decimal
    reserved_g: Decimal
    free_g: Decimal
    expected_leftover_g: Decimal


@dataclass(frozen=True)
class PlanTotals:
    print_s: int
    handling_s: int | None  # attended: removing and loading
    waiting_s: int | None  # printers standing still for any other reason
    reserved_g: Decimal
    spool_loads: int
    visits: int | None
    last_print_finish_at: datetime | None
    project_complete_at: datetime | None  # the last print is off the bed


# --- What does not fit ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SpoolShortfall:
    """``short_g`` more on this one spool, and everything planned plus this run fits."""

    spool_id: str
    needed_g: Decimal
    available_g: Decimal
    short_g: Decimal


class UnplacedReason(StrEnum):
    MISSING_ESTIMATE = "missing_estimate"
    UNKNOWN_FILAMENT = "unknown_filament"
    OLDER_VERSION = "older_version"
    # It could fit on a spool nobody weighed yet; ``missing`` names those spools.
    UNKNOWN_SPOOL_AMOUNT = "unknown_spool_amount"
    GATE_FAILED = "gate_failed"
    WAITS_FOR_UNPLACED = "waits_for_unplaced"
    BLOCKED = "blocked"  # see the blocker with this run
    OUT_OF_TIME = "out_of_time"  # the budget ran out before a place was found
    NOT_FOUND = "not_found"  # everything was tried that the engine knows; that is no proof
    BEYOND_HORIZON = "beyond_horizon"  # the runs need more time than the calendar covers


# The run could still be possible: nothing is proven about it.
UNDECIDED_REASONS = frozenset(
    {UnplacedReason.OUT_OF_TIME, UnplacedReason.NOT_FOUND, UnplacedReason.BEYOND_HORIZON}
)


@dataclass(frozen=True)
class Unplaced:
    run_id: str
    reason: UnplacedReason
    shortfalls: tuple[SpoolShortfall, ...] = ()  # smallest first
    missing: tuple[str, ...] = ()  # "duration", "grams:2", "colour:1", "spool:<id>"
    waits_for: tuple[str, ...] = ()  # run or gate ids


class BlockerKind(StrEnum):
    SPOOL_CAPACITY = "spool_capacity"
    NO_MATCHING_SPOOL = "no_matching_spool"
    SPOOL_PIN = "spool_pin"
    PRINTER_CAPABILITY = "printer_capability"
    CHANNEL_COUNT = "channel_count"
    OPERATOR_WINDOWS = "operator_windows"
    NO_OVERNIGHT_RUNNING = "no_overnight_running"
    START_PIN = "start_pin"
    HARD_DEADLINE = "hard_deadline"


@dataclass(frozen=True)
class Blocker:
    """The constraint that makes the whole impossible, with its numbers."""

    kind: BlockerKind
    run_ids: tuple[str, ...]
    spool_id: str | None = None
    deadline_id: str | None = None
    needed_g: Decimal | None = None
    available_g: Decimal | None = None
    short_g: Decimal | None = None
    needed_s: int | None = None
    available_s: int | None = None
    # The earliest moment that was found instead of the deadline. It is only the best possible one
    # when ``earliest_is_proven``.
    earliest_at: datetime | None = None
    earliest_is_proven: bool = False
    needed_channels: int | None = None
    available_channels: int | None = None


class ProposalKind(StrEnum):
    LEAVE_OUT_OPTIONAL = "leave_out_optional"
    WEIGH_AGAIN_AFTER = "weigh_again_after"
    OTHER_COLOUR = "other_colour"
    LARGER_SPOOL = "larger_spool"
    ALLOW_OVERNIGHT = "allow_overnight"
    MOVE_DEADLINE = "move_deadline"
    RELEASE_PIN = "release_pin"
    SPLIT_PLATE = "split_plate"


@dataclass(frozen=True)
class ProposalOutcome:
    """The plan with only this change applied, and the difference with the plan as it stands."""

    status: PlanStatus
    last_print_finish_at: datetime | None
    project_complete_at: datetime | None
    visits: int | None
    reserved_g: Decimal
    unplaced_run_ids: tuple[str, ...]
    added_run_ids: tuple[str, ...]
    finish_delta_s: int | None
    visits_delta: int | None
    reserved_delta_g: Decimal


@dataclass(frozen=True)
class Proposal:
    """A change the owner could make. Nothing here is applied by the engine."""

    kind: ProposalKind
    run_ids: tuple[str, ...]
    outcome: ProposalOutcome
    relaxes: BlockerKind
    relaxes_locked: bool  # the owner locked this constraint
    after_run_ids: tuple[str, ...] = ()  # weigh the spool once these are printed
    channel: int | None = None
    spool_id: str | None = None  # the spool to weigh, or to print the other colour from
    colour: str | None = None
    minimum_g: Decimal | None = None
    deadline_id: str | None = None
    move_deadline_to: datetime | None = None
    parts: int | None = None
    needs_approval: bool = True
    needs_new_slice: bool = False
    needs_weigh_in: bool = False
    # Grams and time of the changed plate are a guess until it is sliced again.
    rough: bool = False


# --- Why, and what could go wrong ----------------------------------------------------------------


class WinReasonKind(StrEnum):
    FASTEST = "fastest"  # ends at the earliest finish
    SAVES_VISITS = "saves_visits"  # ends later than the fastest plan, with fewer visits
    NO_VISIT_SAVED = "no_visit_saved"  # the tolerance could not save a visit
    AVOIDS_NIGHT_FINISHES = "avoids_night_finishes"
    SOFT_DEADLINES_MET = "soft_deadlines_met"
    SOFT_DEADLINES_LATE = "soft_deadlines_late"


@dataclass(frozen=True)
class WinReason:
    kind: WinReasonKind
    later_s: int | None = None
    visits_saved: int | None = None
    late_s: int | None = None


@dataclass(frozen=True)
class RetryRisk:
    """If this run fails and its filament is gone, no spool can hold a second try."""

    run_id: str
    shortfalls: tuple[SpoolShortfall, ...]


@dataclass(frozen=True)
class PlanResult:
    status: PlanStatus
    levels: tuple[LevelResult, ...]
    planned: tuple[PlannedRun, ...]
    removals: tuple[Removal, ...]
    visits: tuple[Visit, ...]
    spools: tuple[SpoolOutcome, ...]
    totals: PlanTotals
    unplaced: tuple[Unplaced, ...]
    blockers: tuple[Blocker, ...]
    reasons: tuple[WinReason, ...]
    retry_risks: tuple[RetryRisk, ...]
    proposals: tuple[Proposal, ...]
    fastest_finish_at: datetime | None
    fastest_visits: int | None
    # False while a running print has no known end: an order without clock times.
    has_clock_times: bool
    budget_exhausted: bool  # the plan could be better, or was not found, for lack of budget
    unknown_spool_ids: tuple[str, ...]  # left out because nobody knows how much is on them
    horizon_end_at: datetime  # the plan looked no further than this
