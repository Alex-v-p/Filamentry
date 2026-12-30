"""What the Printer page, the list of prints, one print and the connection details are told.

Facts and codes only; the page makes the words. ``None`` is always "unknown". Nothing here holds an
address, access code or serial number.
"""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from filamentry.core.plan_schemas import PlannedPrintOut, PlansOfPrintOut
from filamentry.core.quantities import Grams, Seconds, SignedGrams, UtcInstant
from filamentry.printer.contracts import (
    AttemptState,
    Capability,
    ConnectionProblem,
    OwnerResult,
    StartKnown,
    StretchKind,
)
from filamentry.printer.result_contracts import EndView, SpoolRef
from filamentry.printer.schemas import AttemptView, PrinterView
from filamentry.spools.contracts import SlotContent
from filamentry.spools.service import ExactCost

# --- The Printer page -----------------------------------------------------------------------------


class PageState(StrEnum):
    """The rows of "What the Printer page shows per state" (D6). The first that applies."""

    NO_PRINTER = "no_printer"
    PAUSED_BY_OWNER = "paused_by_owner"
    CONNECTING = "connecting"
    NO_FREE_CONNECTION = "no_free_connection"
    STATUS_LOST = "status_lost"
    STATE_UNKNOWN = "state_unknown"
    PREPARING = "preparing"
    PRINTING = "printing"
    PAUSED = "paused"
    FAILED = "failed"
    CANCELLED = "cancelled"
    FINISHED = "finished"
    ENDED_UNKNOWN = "ended_unknown"
    IDLE = "idle"


class LastReadings(BaseModel):
    """What the printer said last, to stand apart with its time. Never what is so now."""

    received_at: UtcInstant
    progress_pct: float | None
    finish_at: UtcInstant | None
    nozzle_c: float | None
    bed_c: float | None
    active_channel: int | None


class PrinterPage(BaseModel):
    state: PageState
    printer: PrinterView | None
    # On the real clock. None: watching isn't paused, or until the owner turns it on.
    watching_paused_until: UtcInstant | None
    # The print of the headline: it runs, or it ended and nothing took its place yet.
    headline: AttemptView | None
    # How far it is, or how far it came. None as well while the status is lost.
    progress_pct: float | None
    # Only while the status is lost.
    last_known: LastReadings | None
    # Exactly as the printer sends it now.
    error_code: str | None
    # When the last print of this printer ended, for "Idle".
    last_end: EndView | None
    # How many prints wait for the owner, and the one to open when there is only one.
    needs_you: int
    needs_you_print: AttemptView | None
    # The spools of that print with open grams, once it was confirmed.
    needs_you_spools: list[SpoolRef]
    # "Next in your plan": only while nothing prints. Null as well without an accepted plan.
    next_in_plan: PlannedPrintOut | None
    earlier: list[AttemptView]
    active_manual: list[AttemptView] = Field(default_factory=list)


# --- One print over time --------------------------------------------------------------------------


class StretchView(BaseModel):
    """A ``StretchOfPrint``."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: StretchKind
    began_at: UtcInstant
    ended_at: UtcInstant | None
    values: dict[str, str | None]


# --- All prints -----------------------------------------------------------------------------------


class PrintOrder(StrEnum):
    NEWEST = "newest"
    OLDEST = "oldest"
    LONGEST = "longest"
    MOST_FILAMENT = "most_filament"


class PrintRow(BaseModel):
    attempt_id: UUID
    name: str | None
    model_id: UUID | None
    model_name: str | None
    plate_id: UUID | None
    part_names: list[str]
    end: EndView
    started_at: UtcInstant | None
    duration_s: Seconds | None
    duration_is_minimum: bool
    # What the printer said, for a print without a result of the owner.
    reported: AttemptState
    result: OwnerResult | None
    good: int | None
    copies: int | None
    does_not_fit: bool
    needs_you: bool
    # "Possibly the same" as the print before it, and not answered yet.
    is_possibly_the_same: bool
    used_g: Grams | None
    used_is_minimum: bool
    # Of the booked grams. None: not confirmed, or no price or grams is known.
    cost: ExactCost | None
    cost_is_minimum: bool
    # For ``/files/{id}/thumbnail``: the picture of the model. None: show a question mark.
    picture_file_id: UUID | None
    spools: list[SpoolRef]
    is_demo: bool
    is_by_hand: bool
    is_imported: bool


class PrintTotals(BaseModel):
    """Per filter, whatever else is chosen."""

    # Partly good is counted with good, and has no number of its own.
    results: dict[OwnerResult, int]
    needs_you: int
    without_model: int
    by_hand: int
    # The rows of "Prints to confirm": also a logged print that is still printing.
    to_confirm: int


class PrintsPage(BaseModel):
    items: list[PrintRow]
    total: int
    limit: int
    offset: int
    totals: PrintTotals


class PictureOfPrint(StrEnum):
    PHOTO = "photo"
    CAMERA = "camera"
    MODEL = "model"
    NONE = "none"


class SlotAtStart(BaseModel):
    """A slot when the print started, as the owner had set it."""

    channel: int
    content: SlotContent
    spool: SpoolRef | None = None
    # On the spool at that moment, from what is confirmed so far.
    net_g: SignedGrams | None = None
    set_at: UtcInstant | None = None


class CostLine(BaseModel):
    """What one filament of the print cost. ``spool`` None: "Unknown spool"."""

    spool: SpoolRef | None
    channel: int | None
    grams: Grams | None
    # None: no price or no grams.
    cost: ExactCost | None
    # ``grams`` and ``cost`` are only a part: show them as "at least".
    is_minimum: bool


class ReturnedGrams(BaseModel):
    spool: SpoolRef
    grams: Grams


class UnchangedSpool(BaseModel):
    """A spool of the print that gets nothing back. ``net_g`` None: it stays unknown."""

    spool: SpoolRef
    net_g: SignedGrams | None


class RemovalPreview(BaseModel):
    """What "Remove from history" would do, to say in its question."""

    returned: list[ReturnedGrams]
    unchanged: list[UnchangedSpool]
    # A plate of the plan is open again; its name where the plan has one.
    opens_plate: bool
    plate_name: str | None


class PrintPage(BaseModel):
    """One print. ``cost`` is in the currency of the settings."""

    attempt: AttemptView
    # A running manual print shows the choices for Done from this same snapshot.
    basis: str | None = None
    model_id: UUID | None
    model_name: str | None
    # How far it is, or how far it came, by the last status.
    progress_pct: float | None
    # Only while it runs: how old everything about it is.
    last_seen_at: UtcInstant | None
    start_is: StartKnown | None
    started_after: UtcInstant | None
    end: EndView
    duration_s: Seconds | None
    duration_is_minimum: bool
    # Only while it prints and the printer says it now: the time left, and "done about".
    remaining_s: Seconds | None
    finish_at: UtcInstant | None
    slots_at_start: list[SlotAtStart]
    # Empty while it runs, or while nothing says which grams it takes.
    cost_lines: list[CostLine]
    # In whole cents, for a page that shows it as it comes; ``cost_exact`` is not rounded.
    cost: str | None
    cost_exact: ExactCost | None
    cost_is_minimum: bool
    cost_is_estimate: bool
    picture: PictureOfPrint
    # The plate of the accepted plan that this print is. Null: of none.
    planned: PlannedPrintOut | None
    # The plan at that time, for "Open that plan".
    plans: PlansOfPrintOut
    # None: it can't be removed, only a print that was logged by hand can.
    removal: RemovalPreview | None


# --- The connection -------------------------------------------------------------------------------


class StreamDetails(BaseModel):
    """The status or the camera, each on its own."""

    usual_every_s: int
    # Of the camera, while a print runs and nobody looks.
    unwatched_every_s: int | None = None
    last_received_at: UtcInstant | None
    # The last answer at all, also one that couldn't be used.
    last_answer_at: UtcInstant | None
    lost_today: int
    tries_since: int
    next_try_at: UtcInstant | None
    # Pictures that couldn't be read, since the last good one.
    unreadable: int
    problem: ConnectionProblem | None


class AbilityState(StrEnum):
    """Whether the printer gives something. An old value counts as unavailable now."""

    SUPPORTED = "supported"
    UNAVAILABLE_NOW = "unavailable_now"
    NOT_TESTED = "not_tested"  # never seen on this printer
    NOT_SUPPORTED = "not_supported"
    NO_PERMISSION = "no_permission"


class ConnectionDetails(BaseModel):
    printer: PrinterView
    watching_paused_until: UtcInstant | None
    status: StreamDetails
    camera: StreamDetails | None  # None: this printer has none
    support: dict[Capability, AbilityState]


# --- Which model is this? -------------------------------------------------------------------------


class CandidateFact(StrEnum):
    MATCHES = "matches"
    DIFFERS = "differs"
    UNKNOWN = "unknown"


class ModelCandidate(BaseModel):
    """A plate that this print may be of, always with the same four facts."""

    plate_id: UUID
    plate_name: str
    model_id: UUID
    model_name: str
    picture_file_id: UUID | None
    # With more than one the owner chooses the plate too.
    plate_count: int
    name: CandidateFact
    colours: CandidateFact
    time: CandidateFact
    file: CandidateFact
    # The fifth fact, shown only when it is true.
    is_next_in_plan: bool
    already_printed: bool


class ModelCandidates(BaseModel):
    items: list[ModelCandidate]
    # Without candidates: whether it helps to show the models in the same colours.
    models_with_same_colours: int
