"""What goes into the planner engine. What comes out is in ``results.py`` and re-exported here.

Everything is frozen and free of database, network and clock. Identifiers are strings; the caller
passes ``str(uuid)``. Sorting by identifier is the last tie-breaker, so equal input always gives an
equal plan, whatever order the lists arrive in.
"""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from filamentry.planner.engine.owner_hours import (
    DayException,
    DayKind,
    OperatorHours,
    SleepHours,
    TimeSpan,
    WeeklyWindow,
)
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
    "AcceptedPlace",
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
    "HeldLine",
    "InvalidProblemError",
    "Level",
    "LevelResult",
    "LoadedSlot",
    "OperatorHours",
    "OrderPin",
    "PlacePin",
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
    # The owner allows only spools like this, such as one finish. An unknown value never matches.
    only: FilamentMatch | None = None
    # Colours the part accepts once there are new figures for them. They are only an idea to
    # propose, never planned. None: the caller doesn't say, so any colour on hand is an idea.
    other_colours: tuple[str, ...] | None = None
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
    # Which run goes first when all else is equal, lowest first: plate number, then the first
    # project, then the oldest. The caller works it out. Equal ranks fall back on the identifier.
    rank: int = 0
    # The run starts after a whole swap from this moment on, such as when a new slice is ready.
    not_before: datetime | None = None
    # The repeat of a plate whose new slice doesn't exist yet. It is never the next print while
    # another run can go. Without ``not_before``, or with a figure nobody knows, the run and all
    # that wait for it are planned without times, after the others.
    waits_for_slice: bool = False


@dataclass(frozen=True)
class HeldLine:
    """What the accepted plan reserves on a spool for one channel of a run still to be planned."""

    run_id: str
    channel: int
    grams: Decimal


@dataclass(frozen=True)
class Spool:
    """``available_g`` is what this plan may use: without filament held for anything else.

    None means unknown: the spool stays out of the plan and is named in the result.

    A spool that a print outside the plan uses gives less to new lines than it has: ``new_g``. A
    line that was held here already, for no fewer grams than it asks now, may stay beyond that.
    Whatever ``held`` says, the lines together never get more than ``available_g``.
    """

    id: str
    label: str
    material: str | None
    colour: str | None
    available_g: Decimal | None
    brand: str | None = None
    finish: str | None = None
    family: str | None = None
    new_g: Decimal | None = None  # for all lines that are not held together. None: no extra limit
    held: tuple[HeldLine, ...] = ()
    # The caller knows that the weight is old or uncertain enough to be worth a look.
    weigh_may_help: bool = False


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
    # Nothing prints now, but something may still lie on the bed: the first start follows a whole
    # swap, in the same attended stretch. A printer with an active run has that swap anyway.
    swap_before_first: bool = False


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
class PlacePin:
    """This run is the nth to start, counted from 1 over the runs that are planned with times.

    A place past the end means the last place. The caller subtracts what has started.
    """

    run_id: str
    place: int


@dataclass(frozen=True)
class Deadline:
    """All these runs are off the bed by ``at``. A soft deadline ranks plans, a hard one rules."""

    id: str
    label: str
    run_ids: tuple[str, ...]
    at: datetime
    hard: bool
    # Counts the end of the last print, not the moment it is off the bed.
    at_finish: bool = False


@dataclass(frozen=True)
class AcceptedPlace:
    """Where the accepted plan has a run that is still to be planned.

    ``place`` counts like that of a ``PlacePin``; ``spools`` are pairs of channel and spool. Only
    the order of the places matters: when a run drops out, the engine closes the gap.
    """

    run_id: str
    place: int
    spools: tuple[tuple[int, str], ...] = ()


# --- Rules and budget -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Allowances:
    """Seconds around a print. Handling and loading need the owner, cooling does not."""

    handling_s: int = 900  # take the print off and clean, once per print
    cooling_s: int = 0  # after the print, before it may be handled
    loading_s: int = 0  # per spool put into a slot, right before the start
    # Taking off, cleaning, loading and starting are one piece of work: every print starts at the
    # end of a whole swap, also on a printer that stood still. A finished print waits on the bed
    # until the next one can go. A review of a fit test is part of that swap.
    swap_before_every_start: bool = False


@dataclass(frozen=True)
class Rules:
    no_overnight_running: bool = False
    no_overnight_swaps: bool = False
    prefer_daytime_finish: bool = False
    # A plan may end this much later than the fastest one when that saves a visit.
    finish_tolerance_s: int = 1800
    # Two wishes the owner can switch on. They rank plans that end equally well.
    fewer_loads: bool = True
    avoid_leftovers: bool = True
    # Whether that wish goes before the order and the spools of the accepted plan. The caller knows:
    # only when the owner switched it on after that plan was made.
    leftovers_first: bool = False
    # A spool that ends with less than this, but not empty, counts as a leftover.
    unusable_below_g: Decimal = Decimal(50)
    # Constraints the owner locked. A proposal that would relax one says so.
    locked: frozenset[BlockerKind] = frozenset()


@dataclass(frozen=True)
class Budget:
    """``max_steps`` decides how long the search goes on: the same input gives the same plan.

    It counts for the main search. Screening, optional runs, blockers and proposals have shares of
    their own beside it, so the whole answer takes up to about six times as many steps:
    ``PlanResult.steps`` has the real number. Measured with 60 runs and too little filament: 1.1
    million steps for a budget of 300,000, and 2.5 million for one of a million. When some of those
    runs are optional and the needed ones are late as well: 1.7 and 4.6 million.

    ``time_limit_s`` is only a safety net for a machine that is much slower than expected, and only
    works when the caller passes a clock to ``plan``. Choose the steps so that it is never reached.
    When it is, another machine could give another plan, and ``stopped_by_clock`` says so.
    """

    max_steps: int = 300_000
    time_limit_s: float | None = None
    # The changes that ask least of the owner come first. The planner's page shows three.
    most_proposals: int = 12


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
    place_pins: tuple[PlacePin, ...] = ()
    # ASSUMPTION(project-first): "Print this one first" is a rule. Another run may start only while
    # each waiting run of these still waits for a plate, or can't start by then because of the
    # hours. A place the owner pinned goes before this rule.
    first_run_ids: tuple[str, ...] = ()
    # The plan in use now. Of plans that are equally good, the one most like it wins. Only small
    # leftovers and the ranks of the runs count after it (see ``Rules.leftovers_first``).
    accepted: tuple[AcceptedPlace, ...] = ()
    deadlines: tuple[Deadline, ...] = ()
    allowances: Allowances = field(default_factory=Allowances)
    rules: Rules = field(default_factory=Rules)
    # Only for changed plates in proposals: the runs above carry their reserve.
    reserve: ReservePolicy = field(default_factory=ReservePolicy)
    budget: Budget = field(default_factory=Budget)
