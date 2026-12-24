"""What the Printer page, the list of prints, one print and the connection details are told.

Facts and codes only; the page makes the words. ``None`` is always "unknown". Nothing here holds an
address, access code or serial number.
"""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel

from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.printer.contracts import CapabilitySupport, OwnerResult
from filamentry.printer.result_contracts import EndView, SpoolRef
from filamentry.printer.schemas import AttemptView, PrinterView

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


class PrinterPage(BaseModel):
    state: PageState
    printer: PrinterView | None
    # The print of the headline: it runs, or it ended and nothing took its place yet.
    headline: AttemptView | None
    progress_pct: float | None
    error_code: str | None
    # How many prints wait for the owner, and the one to open when there is only one.
    needs_you: int
    needs_you_print: AttemptView | None
    earlier: list[AttemptView]


# --- One print over time --------------------------------------------------------------------------


class StartKnown(StrEnum):
    SEEN = "seen"
    RANGE = "range"  # between two moments
    FIRST_REPORT = "first_report"  # the first report said 0 %
    ALREADY_PRINTING = "already_printing"


class StretchKind(StrEnum):
    STATUS_GAP = "status_gap"
    CAMERA_GAP = "camera_gap"
    PAUSED = "paused"
    NOT_WATCHED = "not_watched"
    READING_CHANGE = "reading_change"
    ERROR_CODE = "error_code"


class StretchView(BaseModel):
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
    model_name: str | None
    part_names: list[str]
    end: EndView
    duration_s: Seconds | None
    duration_is_minimum: bool
    result: OwnerResult | None
    good: int | None
    copies: int | None
    needs_you: bool
    used_g: Grams | None
    used_is_minimum: bool
    spools: list[SpoolRef]
    is_demo: bool
    is_by_hand: bool


class PrintTotals(BaseModel):
    """Per filter, whatever else is chosen."""

    results: dict[OwnerResult, int]
    needs_you: int
    without_model: int
    by_hand: int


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


class PrintPage(BaseModel):
    """One print. ``cost`` is in the currency of the settings."""

    attempt: AttemptView
    start_is: StartKnown | None
    started_after: UtcInstant | None
    end: EndView
    duration_s: Seconds | None
    duration_is_minimum: bool
    spools_at_start: list[SpoolRef]
    cost: str | None
    cost_is_minimum: bool
    cost_is_estimate: bool
    picture: PictureOfPrint


# --- The connection -------------------------------------------------------------------------------


class ConnectionProblem(StrEnum):
    NO_ANSWER = "no_answer"
    REFUSED = "refused"
    DAMAGED_PICTURES = "damaged_pictures"
    SAME_PICTURE = "same_picture"
    NO_FREE_CONNECTION = "no_free_connection"


class StreamDetails(BaseModel):
    """The status or the camera, each on its own."""

    usual_every_s: int
    last_received_at: UtcInstant | None
    # The last answer at all, also one that couldn't be used.
    last_answer_at: UtcInstant | None
    lost_today: int
    tries_since: int
    next_try_at: UtcInstant | None
    unreadable: int
    problem: ConnectionProblem | None


class ConnectionDetails(BaseModel):
    printer: PrinterView
    status: StreamDetails
    camera: StreamDetails | None  # None: this printer has none
    support: dict[str, CapabilitySupport]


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
    name: CandidateFact
    colours: CandidateFact
    time: CandidateFact
    file: CandidateFact
    already_printed: bool
