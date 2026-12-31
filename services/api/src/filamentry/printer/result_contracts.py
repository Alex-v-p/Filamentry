"""What the result form shows, what saving it would do, and the two groups of prints to confirm.

Facts and codes only, never sentences: the words are in docs/design/D6.md. ``None`` is always
"unknown", and grams that nobody may rely on are left out with the reason beside them.
"""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.plan_schemas import PlanEffectOut
from filamentry.core.quantities import Grams, SignedGrams, UtcInstant
from filamentry.core.quick_contracts import StockReview
from filamentry.core.signals import Provenance
from filamentry.library.contracts import FitResult
from filamentry.printer.contracts import OwnerResult, PrintEnd
from filamentry.printer.schemas import AttemptView, UsageLineView

# --- The form -------------------------------------------------------------------------------------


class Said(StrEnum):
    """Where the form starts from."""

    FINISHED = "finished"
    FAILED = "failed"
    CANCELLED = "cancelled"
    ENDED_UNSEEN = "ended_unseen"
    BY_HAND = "by_hand"


class GramsOrigin(StrEnum):
    """Where the grams of a line come from."""

    SLICER = "slicer"
    MEASURED = "measured"  # a weighing after the print says what it used
    TYPED = "typed"


class EmptyBecause(StrEnum):
    """Why no grams are filled in."""

    ESTIMATE_OLD = "estimate_old"
    NOT_CONFIRMED = "not_confirmed"  # the estimate of a plain .gcode
    CHANGED_DURING_PRINT = "changed_during_print"
    OTHER_RESULT = "other_result"  # an estimate only says something about a good print
    NONE = "none"


class SpoolRef(BaseModel):
    spool_id: UUID
    label: str
    code: str | None
    material: str | None
    colour_name: str | None
    colour_hex: str | None


class EndView(BaseModel):
    """When a print ended. ``earliest_at`` None: nobody knows the end of a print logged by hand."""

    ended_by: UtcInstant | None
    earliest_at: UtcInstant | None
    is_seen: bool


class PartLine(BaseModel):
    revision_id: UUID
    model_name: str | None
    part_name: str | None
    revision_label: str | None
    copies: int
    good: int | None
    failed: int | None
    fit: FitResult | None
    asks_fit: bool


class WeighingQuestion(BaseModel):
    """The spool was weighed during the print, or at a moment that may lie before its end."""

    weigh_in_id: UUID | None = None
    counted_after: bool = Field(default_factory=bool)
    weighed_at: UtcInstant
    effective_weighed_at: UtcInstant  # its place in the ledger, on the same clock as the print
    net_g: Grams | None
    seen_running: bool
    # What it had used by then. None: nobody can tell.
    first_part_g: Grams | None


class FormLine(BaseModel):
    """One spool of the print. ``spool`` None: "Unknown spool"."""

    spool: SpoolRef | None
    channel: int | None
    # Only when the slot was changed during the print. None: since its start, or until its end.
    in_slot_from: UtcInstant | None = None
    in_slot_until: UtcInstant | None = None
    # On the spool when the print started, or when this spool joined it.
    before_g: SignedGrams | None = None
    # Filled in when the form opens.
    suggested_g: Grams | None = None
    # The current estimate, for when the owner changes the result to Good.
    estimate_g: Grams | None = None
    origin: GramsOrigin | None = None
    provenance: Provenance | None = None
    line_id: UUID | None = None
    # The estimate comes from a file without its shape.
    shape_not_checked: bool = False
    waste_missing: bool = False
    empty_because: EmptyBecause | None = None
    # The estimate of all spools that were in this slot together. Never filled in.
    together_estimate_g: Grams | None = None
    question: WeighingQuestion | None = None


class SamePrintKind(StrEnum):
    BY_HAND = "by_hand"  # one was logged, the other reported
    POSSIBLY_THE_SAME = "possibly_the_same"  # the printer reported both


class SamePrintQuestion(BaseModel):
    """ "Is it the same print?" The longest overlap is asked about first."""

    kind: SamePrintKind
    other_attempt_id: UUID
    other_name: str | None
    other_started_at: UtcInstant | None
    other_ended_by: UtcInstant | None
    other_is_counted: bool
    # Whether the merged print would still run.
    runs: PrintEnd


class SavedPart(BaseModel):
    revision_id: UUID
    good: int | None
    failed: int | None
    fit: FitResult | None


class SavedResult(BaseModel):
    result: OwnerResult | None
    parts: list[SavedPart]
    lines: list[UsageLineView]
    saved_at: UtcInstant | None
    # Entered while the print still ran, so the grams may be too low.
    before_the_end: bool = False


class ReviewsAsked(BaseModel):
    attempt_id: UUID
    reviews: list[StockReview] = Field(default_factory=list)


class ResultFormFacts(BaseModel):
    """Everything the form is filled with. ``basis`` goes back with the save."""

    attempt_id: UUID | None  # None: a print that is being logged
    version: int | None
    basis: str
    said: Said
    end: EndView
    parts: list[PartLine]
    # Objects that the library doesn't know. They count for no part.
    unrecognised_objects: list[str]
    reviews: list[StockReview] = Field(default_factory=list)
    lines: list[FormLine]
    same_print: SamePrintQuestion | None
    # A result that was saved but isn't counted, as a proposal.
    proposal: SavedResult | None
    saved: SavedResult | None
    camera_picture: bool
    can_weigh: bool
    is_demo: bool


# --- What saving does -----------------------------------------------------------------------------


class SavedAs(StrEnum):
    DONE = "done"
    STAYS_IN_LIST = "stays_in_list"
    # "Not counted yet, maybe the same as another print".
    NOT_COUNTED = "not_counted"


class SpoolEffect(BaseModel):
    """One spool before and after the save. None: unknown."""

    spool: SpoolRef
    before_g: SignedGrams | None
    after_g: SignedGrams | None
    after_is_at_most: bool
    released_g: Grams  # what was held for this print and isn't any more
    over_by_g: Grams | None  # more than the spool should hold
    # What new plates may use then. ``is_held``: nothing, because nobody knows what the print took.
    new_plates_g: Grams | None
    is_held: bool


class ResultEffect(BaseModel):
    overdraw_tokens: list[str] = Field(default_factory=list)
    spools: list[SpoolEffect]
    is_saved_as: SavedAs
    held_unknown_spool: bool
    # Null: no plan is accepted, or this print and its spools aren't in it.
    plan: PlanEffectOut | None


# --- Prints to confirm ----------------------------------------------------------------------------


class NeedsNumber(StrEnum):
    """Why a print needs a number from the owner. The first that applies (J15.18)."""

    RESULT_NOT_KNOWN = "result_not_known"
    STILL_PRINTING = "still_printing"  # logged by hand
    SAME_PRINT = "same_print"
    MERGED = "merged"
    PART_NOT_RECOGNISED = "part_not_recognised"
    SPOOL_UNKNOWN = "spool_unknown"
    SPOOL_CHANGED = "spool_changed"
    WEIGHED_IN_BETWEEN = "weighed_in_between"
    NO_ESTIMATE = "no_estimate"  # also after a failed, cancelled or partly good print
    ESTIMATE_OLD = "estimate_old"
    ESTIMATE_NOT_CONFIRMED = "estimate_not_confirmed"
    MORE_THAN_LEFT = "more_than_left"
    SPOOL_STILL_OPEN = "spool_still_open"  # the other spools are done
    # Nothing is in the way any more; it only waits for "Confirm print".
    NOT_CONFIRMED = "not_confirmed"


class SpoolGrams(BaseModel):
    spool: SpoolRef
    grams: Grams


class WaitingPrint(BaseModel):
    attempt: AttemptView
    # For ``AcceptEstimatesRequest``.
    basis: str
    reason: NeedsNumber | None  # None: it can be accepted
    lines: list[FormLine]


class PrintsToConfirm(BaseModel):
    """Newest end first, an unknown end last."""

    with_estimate: list[WaitingPrint]
    needs_number: list[WaitingPrint]
    # What accepting the first group takes off, and what it leaves alone because of a weighing.
    takes: list[SpoolGrams]
    already_weighed: list[SpoolRef]
    releases: list[SpoolGrams]
