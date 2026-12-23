"""Contract types for managing spools: adding, weighing, adjusting and explaining them.

Part of the module's contract like ``contracts.py``: other modules may import both.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from filamentry.core.signals import Provenance
from filamentry.spools.contracts import ReservationState, SpoolStock

# --- Spools -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SpoolDescription:
    """What the owner says about a spool. Colour is separate from material; most is optional.

    ``price`` and ``bought_net_g`` belong to the spool as it was bought. Changing them is a
    correction: the cost of every print from the spool follows.
    """

    label: str
    material: str
    colour_name: str | None = None
    colour_hex: str | None = None  # "#1a2b3c"
    brand: str | None = None
    finish: str | None = None
    family: str | None = None
    price: Decimal | None = None
    bought_net_g: Decimal | None = None
    notes: str | None = None


@dataclass(frozen=True)
class NewReading:
    """Either a scale reading (``gross_g``) or an amount the owner estimates (``rough_net_g``).

    ``tare_g`` None uses the empty weight saved with the spool. Another value is saved as a new
    version for this and later readings; older readings keep theirs. ``measured_at`` None is now.
    """

    gross_g: Decimal | None = None
    rough_net_g: Decimal | None = None
    tare_g: Decimal | None = None
    measured_at: datetime | None = None


@dataclass(frozen=True)
class NewSpool:
    """``reading`` None: the amount is unknown. ``tare_g`` saves an empty weight without one."""

    description: SpoolDescription
    reading: NewReading | None = None
    tare_g: Decimal | None = None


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


@dataclass(frozen=True)
class SpoolFilter:
    text: str | None = None  # matches the code, label, material, colour and brand
    material: str | None = None
    include_retired: bool = False
    low_stock_only: bool = False


@dataclass(frozen=True)
class SpoolPreferences:
    """``low_stock_g`` None turns the low-stock check off."""

    low_stock_g: Decimal | None
    version: int


# --- Weigh-ins ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class UnconfirmedPrint:
    planned_run_id: UUID | None
    attempt_id: UUID | None
    channel: int | None  # None when unknown, or when the print used the spool on several channels
    label: str | None


@dataclass(frozen=True)
class UsageSuggestion:
    """The scale shows what unconfirmed prints used. Only a proposal: nothing is settled by it.

    ``used_g`` is the usage of the one print in ``prints``. With several prints it is their total,
    and only the owner can divide it.
    """

    used_g: Decimal
    prints: tuple[UnconfirmedPrint, ...]
    # Other prints since the previous weigh-in were deducted by estimate; their error is in here.
    includes_estimates: bool


@dataclass(frozen=True)
class ReadingResult:
    """What a reading does, both for the preview and after saving.

    ``is_latest`` False: a newer reading exists, so this one is history and changes no balance.
    """

    spool_id: UUID
    weigh_in_id: UUID | None  # None in a preview
    is_latest: bool
    reading_net_g: Decimal
    previous_net_g: Decimal | None
    delta_g: Decimal | None  # None when the amount was unknown before
    net_g: Decimal
    reserved_g: Decimal
    available_g: Decimal
    over_reserved_g: Decimal
    suggestion: UsageSuggestion | None


@dataclass(frozen=True)
class RestatedReading:
    weigh_in_id: UUID
    measured_at: datetime
    gross_g: Decimal
    previous_net_g: Decimal
    net_g: Decimal


@dataclass(frozen=True)
class TareCorrection:
    """The effect of "the empty weight was wrong" on readings that used it, and on the balance."""

    spool_id: UUID
    previous_tare_g: Decimal | None
    tare_g: Decimal
    readings: tuple[RestatedReading, ...]
    previous_net_g: Decimal | None
    net_g: Decimal | None


# --- Ledger -------------------------------------------------------------------------------------


class EntryKind(StrEnum):
    USAGE = "usage"
    RECEIPT = "receipt"
    DISPOSAL = "disposal"
    CORRECTION = "correction"


@dataclass(frozen=True)
class NewAdjustment:
    """A change by hand. ``grams`` is positive for a receipt and a disposal, signed for a
    correction."""

    kind: EntryKind
    grams: Decimal
    reason: str
    occurred_at: datetime | None = None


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
