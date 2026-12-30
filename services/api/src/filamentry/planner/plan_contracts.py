"""The words of a calculated plan: states, codes and the facts that its slices share.

A proposal reserves nothing. Only accepting does, for all its lines or for none. The page makes
the short words from the codes; a whole sentence is written on the server (docs/design/D5.md,
"Written sentences"). Unknown is None everywhere: grams, times and states.
"""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from filamentry.core.quantities import Grams
from filamentry.imports.contracts import EstimateState
from filamentry.planner.contracts import PlannerValues

# --- Plans and versions ---------------------------------------------------------------------------


class PlanState(StrEnum):
    """At most one plan is accepted, and at most one proposal is open."""

    PROPOSAL = "proposal"
    ACCEPTED = "accepted"
    TURNED_DOWN = "turned_down"
    # By the next accepted plan, or as a proposal by a newer one. Only the first is a version.
    REPLACED = "replaced"
    UNDONE = "undone"
    FINISHED = "finished"
    REMOVED = "removed"


class CauseCode(StrEnum):
    """Why a plan was calculated. The first one of a plan gives its title."""

    FIRST_PLAN = "first_plan"
    MODEL_ADDED = "model_added"
    PLATES_CHANGED = "plates_changed"  # copies, needed, order, checks or filament in the draft
    PINNED = "pinned"
    LEFT_OUT = "left_out"
    PROJECT_FIRST = "project_first"
    DEADLINE = "deadline"
    RULES = "rules"
    NIGHTS = "nights"
    PRINT_FAILED = "print_failed"
    DID_NOT_FIT = "did_not_fit"
    PRINT_AGAIN = "print_again"
    PRINT_UNLINKED = "print_unlinked"
    SPOOL_WEIGHED = "spool_weighed"
    SPOOL_ADDED = "spool_added"
    NEW_FIGURES = "new_figures"
    NEW_REVISION = "new_revision"
    VISIT_MISSED = "visit_missed"
    EARLIER_VERSION = "earlier_version"
    CALCULATED_AGAIN = "calculated_again"


@dataclass(frozen=True)
class Cause:
    """``facts``: what the title names, in JSON, such as ``plate_name`` or ``spool_label``."""

    code: CauseCode
    facts: dict[str, Any] = field(default_factory=dict)


class LeftOutBy(StrEnum):
    # Stays out of every plan until the owner adds it again.
    OWNER = "owner"
    # Tried again in every calculation.
    PLANNER = "planner"


class PlanLeftOutReason(StrEnum):
    """Why the planner left a plate out: the first that applies, in this order (board K61)."""

    NO_ESTIMATE = "no_estimate"
    NEEDS_NEW_SLICE = "needs_new_slice"
    OLD_ESTIMATE = "old_estimate"
    NOT_CONFIRMED = "not_confirmed"
    SPOOL_NOT_WEIGHED = "spool_not_weighed"
    SPOOL_IN_USE = "spool_in_use"
    NO_SPOOL = "no_spool"
    # Only for an optional plate: a needed one that breaks a must rule gives no plan at all.
    DEADLINE = "deadline"
    TOO_LITTLE_FILAMENT = "too_little_filament"
    WAITS_FOR_PLATE = "waits_for_plate"  # for the fit check of a plate that is left out
    # The time to calculate was up. This never means impossible.
    NOT_FOUND = "not_found"


@dataclass(frozen=True)
class LeftOut:
    """``reason`` None: the owner left it out. Only the facts of the reason are filled in."""

    by: LeftOutBy
    reason: PlanLeftOutReason | None = None
    channel: int | None = None
    spool_id: UUID | None = None
    needed_g: Grams | None = None
    short_g: Grams | None = None
    # A print outside the plan uses that spool, so more can be missing.
    at_least: bool = False
    waits_for_run_id: UUID | None = None


@dataclass(frozen=True)
class PlanLine:
    """One colour of a planned print. ``spool_id`` None: nothing is held for it."""

    channel: int
    spool_id: UUID | None
    # None: nobody knows what is loaded by then.
    slot: int | None
    takes_out_spool_id: UUID | None
    # Without and with the spare. None: unknown, so nothing is reserved.
    estimate_g: Decimal | None
    reserved_g: Decimal | None
    # Two or more colours from a plain .gcode: colour-change waste isn't in the grams.
    waste_missing: bool = False


@dataclass(frozen=True)
class PlanRun:
    """A planned print in one plan. It has its own copy of what it was, because versions stay."""

    run_id: UUID
    plate_id: UUID
    project_id: UUID | None  # None: "Just print it"
    copy_number: int
    try_number: int
    is_demo: bool
    # Counted from 1 over the plates of all projects, started ones included. None: left out.
    place: int | None
    # It had started, or was printed, when the plan was made. Its times are the real ones.
    had_started: bool = False
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    off_bed_at: datetime | None = None
    # The figures the plan was made with. None: it had none.
    estimate_id: UUID | None = None
    estimate_state: EstimateState | None = None
    # The repeat after a fit check: the old figures only keep its place and grams.
    is_placeholder: bool = False
    duration_s: int | None = None
    left_out: LeftOut | None = None
    lines: tuple[PlanLine, ...] = ()


@dataclass(frozen=True)
class NightSwitches:
    """The switches of one column of "Fastest or quieter nights". Accepting saves them as rules."""

    prints_may_run_overnight: bool
    avoid_night_ends: bool
    # Plates that get "Always" with it, because they are too long to fit between two nights.
    exception_plate_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class PlanTotals:
    """None is unknown: one planned print without times makes every total about time unknown."""

    plates_planned: int
    plates_total: int
    reserved_g: Decimal
    print_s: int | None = None
    swap_s: int | None = None
    waiting_s: int | None = None
    visits: int | None = None
    night_ends: int | None = None
    spool_loads: int | None = None
    last_print_ends_at: datetime | None = None
    off_bed_at: datetime | None = None
    # Of the fastest plan that was found, for "ends 16 min later, one visit fewer".
    fastest_ends_at: datetime | None = None
    fastest_visits: int | None = None


@dataclass(frozen=True)
class PlanMadeWith:
    """The settings a plan was calculated with. They never follow a later change.

    ``settings_version`` is ``PlannerSettings.version``. It is what
    ``preferences.leftovers_go_first`` needs of the accepted plan: "Avoid small leftovers" goes
    before the nearest order only while the owner switched it on after that plan was made. So the
    exception ends by accepting a plan made since; nobody clears a mark for it.
    """

    settings_version: int
    settings: PlannerValues


@dataclass(frozen=True)
class PlanBasis:
    """Everything a plan was calculated from, to see at Accept whether it still holds.

    ``fingerprint`` is what the page sends back. ``parts`` has one value per kind of input, so a
    refusal can say which changed. It covers every spool that was looked at, unused ones too.
    """

    fingerprint: str
    parts: dict[str, Any]


@dataclass(frozen=True)
class NewPlan:
    """A calculated plan, ready to be stored as the open proposal."""

    causes: tuple[Cause, ...]
    basis: PlanBasis
    made_with: PlanMadeWith
    totals: PlanTotals
    runs: tuple[PlanRun, ...]
    # Every level of the ranking is proven, so nothing earlier is possible.
    is_proven: bool
    is_demo: bool
    draft_version: int
    # The changes it was calculated with, by field (``draft_field``), and the pins of the accepted
    # plan that still hold. A pin belongs to a plan and to no project, so this is its only place:
    # each new plan takes it over, unless the draft has another value for that field (no place: the
    # pin is gone) or the print has started.
    draft: dict[str, Any] = field(default_factory=dict)
    # What the proposal is about, such as an added project or a failed plate.
    about_project_id: UUID | None = None
    about_plate_id: UUID | None = None
    first_project_id: UUID | None = None
    night_switches: NightSwitches | None = None
    calculation_id: UUID | None = None


@dataclass(frozen=True)
class StoredPlan(NewPlan):
    plan_id: UUID = field(kw_only=True)
    state: PlanState = field(kw_only=True)
    number: int | None = field(kw_only=True)  # None: it was never accepted
    # The accepted plan when this one was made. None: there was none.
    previous_plan_id: UUID | None = field(kw_only=True)
    made_at: datetime = field(kw_only=True)
    accepted_at: datetime | None = field(kw_only=True)
    # Turned down, replaced, undone, finished or removed.
    closed_at: datetime | None = field(kw_only=True)


# --- Calculating ----------------------------------------------------------------------------------


class CalculationKind(StrEnum):
    PROPOSAL = "proposal"
    # The three plans of "Fastest or quieter nights". It never replaces a proposal.
    NIGHTS = "nights"


class CalculationState(StrEnum):
    WAITING = "waiting"
    RUNNING = "running"
    DONE = "done"
    CANCELLED = "cancelled"
    REPLACED = "replaced"  # by a newer calculation
    FAILED = "failed"  # by a fault of the app


# At most one of each kind is in these states.
BUSY_STATES = (CalculationState.WAITING, CalculationState.RUNNING)


class CalculationOutcome(StrEnum):
    NEW_PLAN = "new_plan"
    SAME_AS_ACCEPTED = "same_as_accepted"
    # Proven: a must rule on time can't be kept.
    NO_PLAN = "no_plan"
    TIME_WAS_UP = "time_was_up"  # without any plan. This never means impossible
    INPUT_CHANGED = "input_changed"
    # Nothing was calculated.
    NO_HOURS = "no_hours"
    END_UNKNOWN = "end_unknown"
    NOTHING_TO_PLAN = "nothing_to_plan"


class BrokenRule(StrEnum):
    SWAP_HOURS = "swap_hours"
    NO_OVERNIGHT = "no_overnight"
    DEADLINE = "deadline"
    PIN = "pin"


class NightChoice(StrEnum):
    FASTEST = "fastest"
    NO_ENDS_AT_NIGHT = "no_ends_at_night"
    NO_PRINTING_AT_NIGHT = "no_printing_at_night"


# --- Accepting ------------------------------------------------------------------------------------


class ChangedInput(StrEnum):
    """What changed since a proposal was calculated."""

    DRAFT = "draft"
    WEIGHT = "weight"
    SLOT = "slot"
    ESTIMATE = "estimate"
    RULES = "rules"
    PROJECT = "project"
    PRINT = "print"
    FIRST_START_PASSED = "first_start_passed"


class PlanRefusal(StrEnum):
    """Why a plan can't be accepted, undone, removed or proposed. The page has the words."""

    # A newer plan was accepted on another device.
    ACCEPTED_ELSEWHERE = "accepted_elsewhere"
    DRAFT_CHANGED = "draft_changed"
    PLAN_CHANGED = "plan_changed"  # with ``changed``, a list of ``ChangedInput``
    NOTHING_PLANNED = "nothing_planned"
    NOT_OPEN = "not_open"  # this proposal was replaced or decided already
    # The first build of a model asks once whether the pieces printed before it count.
    PIECES_NOT_ANSWERED = "pieces_not_answered"
    PIECES_TAKEN = "pieces_taken"  # with the new numbers; nothing is made
    NO_ACCEPTED_PLAN = "no_accepted_plan"


@dataclass(frozen=True)
class PrintedBefore:
    """The owner's answer about pieces of one revision that were printed before this build.

    ``offered`` is the number he saw. With fewer pieces left by now nothing is made.
    """

    project_id: UUID
    revision_id: UUID
    use_them: bool
    offered: int


@dataclass(frozen=True)
class AcceptedPlan:
    plan_id: UUID
    number: int
    # The same request, or another device, had accepted it before. Nothing changed now.
    was_accepted: bool
    event_id: UUID | None  # for Undo. None: it was accepted before
    reserved_g: Decimal
    spools: int


@dataclass(frozen=True)
class ExtraWanted:
    """New figures of a planned print ask more than the plan reserved (criterion 59).

    Nobody else gets these grams until a new plan is accepted, though they aren't reserved.
    """

    run_id: UUID
    channel: int
    spool_id: UUID
    extra_g: Decimal


# --- The draft ------------------------------------------------------------------------------------


class DraftKind(StrEnum):
    COPIES = "copies"
    NEEDED = "needed"
    AFTER = "after"  # "Prints after"
    FIT_CHECK = "fit_check"
    OVERNIGHT = "overnight"
    FILAMENT = "filament"  # the must rule of one colour: brand, family, finish or one spool
    REMOVED = "removed"  # "Remove from this plan"
    PRINT_AGAIN = "print_again"
    PIN = "pin"
    SPOOL = "spool"  # chosen for one planned print
    APPROVAL = "approval"  # another colour or material for one planned print
    LEFT_OUT = "left_out"
    DEADLINE = "deadline"
    PARTS = "parts"  # sets, parts and colours of a model with several parts
    PROJECT_FIRST = "project_first"


def draft_field(kind: DraftKind, *about: UUID | int) -> str:
    """The name of a value in the draft: its kind, then what it is about. Per name the last change
    counts. ``schemas_draft.field_of`` knows what each kind is about."""
    return ":".join(str(part) for part in (kind, *about))


# --- Projects and pieces --------------------------------------------------------------------------


class LinkKind(StrEnum):
    ORDER = "order"  # "Prints after"
    FIT = "fit"  # order, and waiting for the fit check of the first plate


class PieceReason(StrEnum):
    """How a piece came to count for a project."""

    PLANNED = "planned"
    PRINTED_BEFORE = "printed_before"
    MOVED = "moved"  # a spare that the owner gave to this project


class FitCheckAnswer(StrEnum):
    FITS = "fits"
    DOES_NOT_FIT = "does_not_fit"
    NOT_SURE = "not_sure"  # the same as no answer: what waits goes on waiting


@dataclass(frozen=True)
class PartProgress:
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
    failed_later: bool = False


@dataclass(frozen=True)
class RevisionQuestion:
    """Good pieces of a revision that is no longer the one in use. They don't count until the owner
    keeps them, and nobody said yet whether they are printed again (D10, Q7)."""

    revision_id: UUID
    part_id: UUID
    part_name: str | None
    revision_label: str
    in_use_label: str
    pieces: int


@dataclass(frozen=True)
class GoodPrint:
    """Good pieces of one print that belong to this project, also those that don't count now."""

    attempt_id: UUID
    revision_id: UUID
    pieces: int


@dataclass(frozen=True)
class BuildProgress:
    """Worked out at every read. Only pieces the owner called good count.

    ``plates_unknown``: prints whose contents nobody knows. Their pieces are never counted as 0.
    """

    project_id: UUID
    pieces_ready: int
    pieces_needed: int
    plates_unknown: int
    plates_done: int
    plates_total: int
    is_complete: bool
    parts: tuple[PartProgress, ...] = ()
    # Only of an open project: a closed one keeps the count it had.
    revision_questions: tuple[RevisionQuestion, ...] = ()
    good_prints: tuple[GoodPrint, ...] = ()


# --- While the plan runs --------------------------------------------------------------------------


class RowStatus(StrEnum):
    """The status of a plate's row, the first that applies in this order (D5, "Row status")."""

    FAILED = "failed"
    PARTLY_GOOD = "partly_good"
    CANCELLED = "cancelled"
    TO_CONFIRM = "to_confirm"
    PRINTING = "printing"
    FINISHED = "finished"
    LEFT_OUT_BY_YOU = "left_out_by_you"
    NO_ESTIMATE = "no_estimate"
    WAITS_FOR_SLICE = "waits_for_slice"
    NEEDS_NEW_SLICE = "needs_new_slice"
    OLD_ESTIMATE = "old_estimate"
    NOT_CONFIRMED = "not_confirmed"
    SPOOL_NOT_WEIGHED = "spool_not_weighed"
    SPOOL_IN_USE = "spool_in_use"
    NO_SPOOL = "no_spool"
    DEADLINE = "deadline"
    TOO_LITTLE_FILAMENT = "too_little_filament"
    WAITS_FOR_PLATE = "waits_for_plate"
    WAITS_FOR_FIT = "waits_for_fit"
    NOT_FOUND = "not_found"
    PLANNED = "planned"


class EndKnownFrom(StrEnum):
    """Where the end of the running print comes from, the best source first."""

    PRINTER = "printer"
    OWNER = "owner"
    ESTIMATE = "estimate"  # its start plus the estimate


@dataclass(frozen=True)
class ForecastRun:
    """A planned print on the times that are expected now. Finished and running ones are real."""

    run_id: UUID
    place: int
    # The swap before it. None for what has started, and without clock times.
    swap_from: datetime | None
    starts_at: datetime | None
    ends_at: datetime | None
    off_bed_at: datetime | None
    has_started: bool
    has_ended: bool
    # The times say "about": something before them waits for a slice or for current figures.
    starts_tentative: bool = False
    ends_tentative: bool = False
    # "If it fits": it waits for this fit check.
    waits_for_fit_of: UUID | None = None


@dataclass(frozen=True)
class ForecastVisit:
    """One stretch of swap hours in which at least one thing is done."""

    window_start_at: datetime
    window_end_at: datetime
    first_action_at: datetime
    last_action_at: datetime
    takes_off: tuple[UUID, ...]
    starts: tuple[UUID, ...]


@dataclass(frozen=True)
class Forecast:
    """The accepted plan on the clock as it is now. Order and spools never change here."""

    plan_id: UUID
    made_at: datetime
    # False: the end of the running print is unknown, so there is an order and no times.
    has_clock_times: bool
    end_known_from: EndKnownFrom | None  # None: nothing prints, or its end is unknown
    runs: tuple[ForecastRun, ...]
    visits: tuple[ForecastVisit, ...]
    last_print_ends_at: datetime | None
    off_bed_at: datetime | None
    # The latest arrival that moves neither the next visit nor the end. None: no slack is known.
    latest_arrival_at: datetime | None


@dataclass(frozen=True)
class ExtraPrint:
    """A print that isn't in the plan and takes the printer before the next plate."""

    duration_s: int


class MissedVisitAnswer(StrEnum):
    # It printed: the owner then marks it as started, with its time.
    STARTED = "started"
    NOT_STARTED = "not_started"
    # "The visit was missed" was read, and doesn't come back for this visit.
    SEEN = "seen"


class SeenNote(StrEnum):
    """Notes that come once. The key next to it says about what."""

    ROOM_IN_PLAN = "room_in_plan"  # key: the plate. "Keep it left out"
    SHORT_AFTER_WEIGHING = "short_after_weighing"  # key: the weighing. "Keep my plan"
    RETRY_RISK = "retry_risk"  # key: the planned print. "Keep the plan"
    RULE_BROKEN = "rule_broken"  # key: the plan and the version of the rules
    PRINT_OUTSIDE = "print_outside"  # key: the print. "Leave it out of the plan"


class ReminderDone(StrEnum):
    WEIGHED = "weighed"
    CONFIRMED = "confirmed"
