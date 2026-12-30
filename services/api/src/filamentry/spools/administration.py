"""Contract types for managing spools: adding, weighing, adjusting and explaining them.

Part of the module's contract like ``contracts.py``: other modules may import both.
"""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from filamentry.core.signals import Provenance
from filamentry.spools.contracts import ReservationState, SpoolStock
from filamentry.spools.free_filament_types import FreeFilament
from filamentry.spools.history_contracts import NotCountedReason

DEFAULT_WEIGHT_OLD_AFTER_DAYS = 30

# --- Spools -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SpoolDescription:
    """What the owner says about a spool. Colour is separate from material; most is optional.

    ``price`` and ``bought_net_g`` belong to the spool as it was bought. Changing them is a
    correction: the cost of every print from the spool follows.
    """

    label: str | None = None
    material: str | None = None
    colour_name: str | None = None
    colour_hex: str | None = None  # "#1a2b3c"
    brand: str | None = None
    finish: str | None = None
    family: str | None = None
    price: Decimal | None = None
    bought_net_g: Decimal | None = None
    notes: str | None = None
    lot: str | None = None


class WeighedWhen(StrEnum):
    """The owner's answer when a print was using the spool ("After weighing during a print", D4)."""

    BEFORE = "before"
    AFTER_START = "after_start"
    AFTER_END = "after_end"  # counts for this spool only
    NOT_SURE = "not_sure"  # the reading is kept and doesn't count


@dataclass(frozen=True)
class NewReading:
    """Either a scale reading (``gross_g``) or an amount the owner types (``rough_net_g``).

    ``tare_g`` None uses the empty weight saved with the spool. Another value is saved as a new
    version for this and later readings; older readings keep theirs. Without any empty weight a
    scale reading is kept, and counts as soon as that weight is entered. ``measured_at`` None is
    now.

    ``when`` goes with ``during_attempt_id``, the print it is about. ``place_at`` is only for a
    sample spool: the place in its history on the clock of the recording, while ``measured_at``
    stays the real time. ``corrects_amount``: "The number was wrong", with an optional ``note``.
    The earlier combined flow uses saved_with_print. With retain_uncounted, an uncertain
    weighing stands on its own and a heavier credible weighing asks for consent.
    """

    gross_g: Decimal | None = None
    rough_net_g: Decimal | None = None
    tare_g: Decimal | None = None
    measured_at: datetime | None = None
    when: WeighedWhen | None = None
    during_attempt_id: UUID | None = None
    place_at: datetime | None = None
    corrects_amount: bool = False
    note: str | None = None
    saved_with_print: bool = False
    retain_uncounted: bool = False
    override_tokens: tuple[str, ...] = ()
    # The filament form owns both its rolled-back preview and the corresponding
    # value-bound gain warning. Direct spool saves use the ledger warning.
    gain_checked_by_form: bool = False


@dataclass(frozen=True)
class NewSpool:
    """``reading`` None: the amount is unknown. ``tare_g`` saves an empty weight without one.

    ``tare_copied_from``: the empty weight is that of a similar spool, by this name, so it is a
    guess until the owner confirms it.
    """

    description: SpoolDescription = field(default_factory=SpoolDescription)
    reading: NewReading | None = None
    tare_g: Decimal | None = None
    tare_copied_from: str | None = None


@dataclass(frozen=True)
class SpoolDetails:
    """A spool as the owner sees it. ``gross_g`` and ``tare_g`` belong to the latest reading."""

    stock: SpoolStock
    description: SpoolDescription
    gross_g: Decimal | None
    tare_g: Decimal | None
    saved_tare_g: Decimal | None  # the current empty weight, to fill in at the next weigh-in
    expected_leftover_g: Decimal | None  # after the reserved prints, without their margin
    over_reserved_g: Decimal | None  # above 0: the plan no longer fits
    # Reserved for prints whose usage is not confirmed but already is in the latest weigh-in.
    weighed_holds_g: Decimal
    retired_at: datetime | None
    created_at: datetime
    version: int
    tare_is_guess: bool = False  # of the current empty weight
    tare_copied_from: str | None = None
    label_printed_at: datetime | None = None


@dataclass(frozen=True)
class SpoolFilter:
    text: str | None = None  # matches the code, label, material, colour and brand
    material: str | None = None
    include_retired: bool = False
    low_stock_only: bool = False


@dataclass(frozen=True)
class SpoolPreferences:
    """``low_stock_g`` None turns the low-stock check off.

    A weighing older than ``weight_old_after_days`` is an "Old reading".
    """

    low_stock_g: Decimal | None
    version: int
    weight_old_after_days: int = DEFAULT_WEIGHT_OLD_AFTER_DAYS


class UsedUpObstacle(StrEnum):
    """Why a spool can't be marked as used up. The first that applies, in this order."""

    OPEN_RESERVATIONS = "open_reservations"
    PRINT_RUNNING = "print_running"
    PRINT_NOT_CONFIRMED = "print_not_confirmed"
    GRAMS_UNKNOWN = "grams_unknown"  # confirmed with "Don't know yet"


@dataclass(frozen=True)
class CannotBeUsedUp:
    """``attempt_id`` and ``print_label``: the print that stands in the way, if it is one."""

    spool_id: UUID
    obstacle: UsedUpObstacle
    attempt_id: UUID | None = None
    print_label: str | None = None


@dataclass(frozen=True)
class LastPrintCost:
    """The last confirmed print with known grams from this spool, for its own part only.

    ``cost`` None: the spool has no price. ``is_minimum``: "At least", a part is unknown.
    """

    attempt_id: UUID
    label: str | None
    grams: Decimal
    cost: Decimal | None
    is_minimum: bool


# --- Weigh-ins ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class UnconfirmedPrint:
    planned_run_id: UUID | None
    attempt_id: UUID | None
    channel: int | None  # None when unknown, or when the print used the spool on several channels
    label: str | None


@dataclass(frozen=True)
class UsageSuggestion:
    """The scale shows what an unconfirmed print used. Only a proposal: nothing is settled by it.

    Only given for exactly one print, with a known result, on a spool whose amount before was
    reliable: measured, without estimates since. So ``prints`` has one print, and
    ``includes_estimates`` is always False.
    """

    used_g: Decimal
    prints: tuple[UnconfirmedPrint, ...]
    includes_estimates: bool = False


@dataclass(frozen=True)
class ReadingResult:
    """What a reading does, both for the preview and after saving.

    ``is_latest`` False: it changes no balance, because a newer amount counts or because it is kept
    without counting (``not_counted``). ``reading_net_g`` None: the empty weight isn't known.
    """

    spool_id: UUID
    weigh_in_id: UUID | None  # None in a preview
    is_latest: bool
    reading_net_g: Decimal | None
    previous_net_g: Decimal | None
    delta_g: Decimal | None  # None when the amount was or stays unknown
    net_g: Decimal | None
    reserved_g: Decimal
    available_g: Decimal | None
    over_reserved_g: Decimal
    suggestion: UsageSuggestion | None
    not_counted: NotCountedReason | None = None
    event_id: UUID | None = field(default=None, compare=False)


@dataclass(frozen=True)
class RestatedReading:
    weigh_in_id: UUID
    measured_at: datetime
    gross_g: Decimal
    previous_net_g: Decimal | None  # None: it had no empty weight, so it didn't count
    net_g: Decimal | None


@dataclass(frozen=True)
class TareCorrection:
    """The effect of "the empty weight was wrong" on readings that used it, and on the balance."""

    spool_id: UUID
    previous_tare_g: Decimal | None
    tare_g: Decimal
    readings: tuple[RestatedReading, ...]
    previous_net_g: Decimal | None
    net_g: Decimal | None
    after: FreeFilament
    # The entry in the history, for Undo. None in a preview, and when nothing changed.
    event_id: UUID | None = None


# --- Ledger -------------------------------------------------------------------------------------


class EntryKind(StrEnum):
    USAGE = "usage"
    RECEIPT = "receipt"
    DISPOSAL = "disposal"
    CORRECTION = "correction"


@dataclass(frozen=True)
class NewAdjustment:
    """A change by hand. ``grams`` is what was added (receipt) or thrown away (disposal).

    A correction is refused here: it is a new absolute amount (``NewReading.corrects_amount``).
    """

    kind: EntryKind
    grams: Decimal
    reason: str = ""  # an optional note, at most 200 characters
    occurred_at: datetime | None = None
    # Only for a sample spool: its place in the history on the clock of the recording.
    place_at: datetime | None = None


@dataclass(frozen=True)
class LedgerStep:
    """One line of the explanation of a balance.

    ``kind`` None: a reading. ``counts`` is True for the latest reading and what took effect after
    it; everything else is history or already contained in that reading. ``balance_g`` is the
    balance right after this step, or None while the amount was unknown.
    """

    id: UUID
    kind: EntryKind | None
    occurred_at: datetime
    recorded_at: datetime
    grams: Decimal | None  # an entry's change; for a reading the difference it revealed
    balance_g: Decimal | None
    counts: bool
    provenance: Provenance
    gross_g: Decimal | None = None
    tare_g: Decimal | None = None
    reason: str | None = None
    attempt_id: UUID | None = None
    settlement_number: int | None = None
    reverses_id: UUID | None = None


@dataclass(frozen=True)
class SpoolReservation:
    """``already_weighed``: the latest reading contains its usage, so it lowers nothing."""

    planned_run_id: UUID
    channel: int | None
    label: str
    reserved_g: Decimal
    estimate_g: Decimal
    state: ReservationState
    already_weighed: bool


@dataclass(frozen=True)
class BalanceExplanation:
    """Why a spool has this number: start at ``anchor`` and add ``counted`` step by step.

    ``contained`` are the entries between the previous reading and the anchor: the scale has
    already seen them, so they are not deducted again.
    """

    spool_id: UUID
    net_g: Decimal | None
    reserved_g: Decimal
    available_g: Decimal | None
    anchor: LedgerStep | None
    counted: tuple[LedgerStep, ...]
    contained: tuple[LedgerStep, ...]
    reservations: tuple[SpoolReservation, ...]
