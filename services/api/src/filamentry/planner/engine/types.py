"""What goes into the planner engine. What comes out is in ``results.py`` and re-exported here.

Everything is frozen and free of database, network and clock. Identifiers are strings; the caller
passes ``str(uuid)``. Sorting by identifier is the last tie-breaker, so equal input always gives an
equal plan, whatever order the lists arrive in.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from enum import StrEnum

from filamentry.planner.engine.results import (
    Blocker,
    BlockerKind,
    Level,
    LevelResult,
    PlannedChannel,
    PlannedRun,
    PlanResult,
    PlanStatus,
    PlanTotals,
    Proposal,
    ProposalKind,
    ProposalOutcome,
    Removal,
    RetryRisk,
    SlotLoad,
    SpoolOutcome,
    SpoolShortfall,
    SpoolUse,
    Unplaced,
    UnplacedReason,
    Visit,
    WinReason,
    WinReasonKind,
)

__all__ = [
    "ActiveRun",
    "Allowances",
    "Blocker",
    "BlockerKind",
    "Budget",
    "ChannelNeed",
    "CompletedRun",
    "DayException",
    "DayKind",
    "Deadline",
    "Dependency",
    "FilamentMatch",
    "FitGate",
    "GateState",
    "InvalidProblemError",
    "Level",
    "LevelResult",
    "LoadedSlot",
    "OperatorHours",
    "OrderPin",
    "PlanResult",
    "PlanStatus",
    "PlanTotals",
    "PlannedChannel",
    "PlannedRun",
    "PlanningProblem",
    "Printer",
    "Proposal",
    "ProposalKind",
    "ProposalOutcome",
    "Removal",
    "ReservePolicy",
    "RetryRisk",
    "Rules",
    "Run",
    "SleepHours",
    "SlotLoad",
    "Spool",
    "SpoolOutcome",
    "SpoolPin",
    "SpoolShortfall",
    "SpoolUse",
    "StartPin",
    "TimeSpan",
    "Unplaced",
    "UnplacedReason",
    "Visit",
    "WeeklyWindow",
    "WinReason",
    "WinReasonKind",
]


class InvalidProblemError(ValueError):
    """The input contradicts itself, for example a dependency on a run that does not exist."""


# --- Filament and runs ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FilamentMatch:
    """A filament the owner accepts. Every field that is set must match; None does not matter."""

    material: str | None = None
    colour: str | None = None
    brand: str | None = None
    finish: str | None = None
    family: str | None = None  # product line, such as "PETG HF"
    spool_id: str | None = None


@dataclass(frozen=True)
class ReservePolicy:
    """How much more than the estimate a channel holds back: ``ceil(grams x factor + fixed)``."""

    factor: Decimal = Decimal("1.08")
    fixed_g: Decimal = Decimal(3)


@dataclass(frozen=True)
class ChannelNeed:
    """One filament of a plate. Build it with ``reserve.channel_need`` to get the reserve right.

    ``material``, ``colour``, ``grams`` and ``reserve_g`` are None when nobody knows them. An
    unknown colour is not "any colour": the run stays out until a pin or alternative names a spool.
    """

    channel: int
    material: str | None
    colour: str | None
    grams: Decimal | None
    reserve_g: Decimal | None
    alternatives: tuple[FilamentMatch, ...] = ()
    # Whether this channel may continue on a second spool mid-print. None: as the run says.
    allow_spool_switch: bool | None = None


@dataclass(frozen=True)
class Run:
    """One plate, one copy, once. Completed and active runs are given separately, not here."""

    id: str
    plate_id: str
    label: str
    channels: tuple[ChannelNeed, ...]
    duration_s: int | None
    copy: int = 1
    optional: bool = False
    # The plate holds a part revision that is no longer in use. It stays out of the plan until the
    # owner allows the older version for this project.
    holds_older_version: bool = False
    older_version_allowed: bool = False
    # How many separate pieces lie on the plate. A single piece cannot be split over two plates.
    pieces: int | None = None
    # Everything the printer must offer, such as "nozzle:0.4". Compared as plain text.
    requires: frozenset[str] = frozenset()
    # None: any printer that offers what the run requires.
    printer_ids: frozenset[str] | None = None
    # None: as the project rule says. False is the owner's exception for this plate.
    no_overnight_running: bool | None = None
    no_overnight_swaps: bool | None = None
    allow_spool_switch: bool = False


@dataclass(frozen=True)
class Spool:
    """``available_g`` is what this plan may use: without filament held for anything else.

    None means unknown: the spool stays out of the plan and is named in the result.
    """

    id: str
    label: str
    material: str | None
    colour: str | None
    available_g: Decimal | None
    brand: str | None = None
    finish: str | None = None
    family: str | None = None


# --- Printers and work that already happened -----------------------------------------------------


@dataclass(frozen=True)
class LoadedSlot:
    slot: int  # 1-based
    spool_id: str


@dataclass(frozen=True)
class Printer:
    id: str
    label: str
    channel_count: int
    capabilities: frozenset[str] = frozenset()
    loaded: tuple[LoadedSlot, ...] = ()


@dataclass(frozen=True)
class CompletedRun:
    run_id: str
    ended_at: datetime | None = None


@dataclass(frozen=True)
class ActiveRun:
    """The job on the bed now. ``finish_at`` None: unknown, so the plan gives an order, no times."""

    run_id: str
    printer_id: str
    finish_at: datetime | None
    spool_ids: tuple[str, ...] = ()


# --- Constraints ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Dependency:
    """``after`` starts once ``before`` is off the bed."""

    before: str
    after: str


class GateState(StrEnum):
    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"


@dataclass(frozen=True)
class FitGate:
    """The owner checks the test runs before the dependents may start.

    The review is attended work: ``review_s`` lies inside one operator window, after the last test
    came off the bed.
    """

    id: str
    label: str
    tests: tuple[str, ...]
    dependents: tuple[str, ...]
    state: GateState = GateState.PENDING
    review_s: int = 0


@dataclass(frozen=True)
class SpoolPin:
    run_id: str
    channel: int
    spool_id: str


@dataclass(frozen=True)
class OrderPin:
    """These runs start in this order. Other runs may come in between."""

    run_ids: tuple[str, ...]


@dataclass(frozen=True)
class StartPin:
    run_id: str
    start_at: datetime


@dataclass(frozen=True)
class Deadline:
    """All these runs are off the bed by ``at``. A soft deadline ranks plans, a hard one rules."""

    id: str
    label: str
    run_ids: tuple[str, ...]
    at: datetime
    hard: bool


# --- The owner's time ----------------------------------------------------------------------------


@dataclass(frozen=True)
class TimeSpan:
    """Local wall-clock time. An end at or before the start is on the next day."""

    start: time
    end: time


@dataclass(frozen=True)
class WeeklyWindow:
    weekday: int  # 0 is Monday
    span: TimeSpan


class DayKind(StrEnum):
    AWAY = "away"
    HOME = "home"  # available whenever awake
    CUSTOM = "custom"


@dataclass(frozen=True)
class DayException:
    """Replaces the weekly windows that start on one local day."""

    day: date
    kind: DayKind
    windows: tuple[TimeSpan, ...] = ()


@dataclass(frozen=True)
class SleepHours:
    span: TimeSpan


@dataclass(frozen=True)
class OperatorHours:
    timezone: str
    weekly: tuple[WeeklyWindow, ...]
    exceptions: tuple[DayException, ...] = ()
    sleep: SleepHours | None = None


@dataclass(frozen=True)
class Allowances:
    """Seconds around a print. Handling and loading need the owner, cooling does not."""

    handling_s: int = 900  # take the print off and clean, once per print
    cooling_s: int = 0  # after the print, before it may be handled
    loading_s: int = 0  # per spool put into a slot, right before the start


@dataclass(frozen=True)
class Rules:
    no_overnight_running: bool = False
    no_overnight_swaps: bool = False
    prefer_daytime_finish: bool = False
    # A plan may end this much later than the fastest one when that saves a visit.
    finish_tolerance_s: int = 1800
    # ASSUMPTION(B6-leftover): a remainder below this is too small to use. The handover asks for
    # small unusable leftovers without saying when a leftover is unusable.
    unusable_below_g: Decimal = Decimal(50)
    # Constraints the owner locked. A proposal that would relax one says so.
    locked: frozenset[BlockerKind] = frozenset()


@dataclass(frozen=True)
class Budget:
    """``max_steps`` alone gives the same plan every time.

    ``time_limit_s`` only works when the caller passes a clock to ``plan``; a slow machine can then
    end up with another, still valid plan.
    """

    max_steps: int = 300_000
    time_limit_s: float | None = None


@dataclass(frozen=True)
class PlanningProblem:
    as_of: datetime  # nothing starts before this instant
    runs: tuple[Run, ...]
    spools: tuple[Spool, ...]
    printers: tuple[Printer, ...]
    hours: OperatorHours
    dependencies: tuple[Dependency, ...] = ()
    gates: tuple[FitGate, ...] = ()
    completed: tuple[CompletedRun, ...] = ()
    active: tuple[ActiveRun, ...] = ()
    spool_pins: tuple[SpoolPin, ...] = ()
    order_pins: tuple[OrderPin, ...] = ()
    start_pins: tuple[StartPin, ...] = ()
    deadlines: tuple[Deadline, ...] = ()
    allowances: Allowances = field(default_factory=Allowances)
    rules: Rules = field(default_factory=Rules)
    # Only for changed plates in proposals: the runs above carry their reserve.
    reserve: ReservePolicy = field(default_factory=ReservePolicy)
    budget: Budget = field(default_factory=Budget)
