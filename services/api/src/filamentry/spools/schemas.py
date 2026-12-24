"""Request and response shapes of the spools routes. Grams travel as strings such as "12.5"."""

from dataclasses import asdict
from decimal import Decimal
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, WithJsonSchema

from filamentry.core.quantities import Grams, SignedGrams, UtcInstant
from filamentry.core.signals import Provenance
from filamentry.core.text import StorableText
from filamentry.spools.administration import (
    EntryKind,
    NewAdjustment,
    NewReading,
    NewSpool,
    SpoolDescription,
    SpoolDetails,
)
from filamentry.spools.contracts import AmountState, ReservationState, SlotChange, SlotKind
from filamentry.spools.history_contracts import NotCountedReason

Money = Annotated[
    Decimal,
    Field(ge=0, max_digits=10, decimal_places=2, allow_inf_nan=False),
    PlainSerializer(lambda value: format(value, ".2f"), return_type=str, when_used="json"),
    WithJsonSchema(
        {
            "type": "string",
            "format": "decimal",
            "pattern": r"^\d+(\.\d{1,2})?$",
            "examples": ["19.95"],
        }
    ),
]

ShortText = Annotated[StorableText, Field(max_length=120)]
LongText = Annotated[StorableText, Field(max_length=2000)]

# The limits of D4, "Add a spool" and "One spool".
Name = Annotated[StorableText, Field(max_length=60)]
Material = Annotated[StorableText, Field(max_length=20)]
SpoolNote = Annotated[StorableText, Field(max_length=4000)]
CorrectionNote = Annotated[StorableText, Field(max_length=200)]
EnteredPrice = Annotated[Money, Field(le=Decimal("9999.99"))]
EnteredGrams = Annotated[Grams, Field(le=9999, decimal_places=2)]
EmptyWeight = Annotated[Grams, Field(le=2000, decimal_places=2)]
FullWeight = Annotated[Grams, Field(ge=1, le=10_000, decimal_places=2)]


class _FromService(BaseModel):
    """A response that copies the service's dataclass field by field."""

    model_config = ConfigDict(from_attributes=True)


# --- Spools -------------------------------------------------------------------------------------


class SpoolFields(BaseModel):
    """What the owner says about a spool. Colour is separate from material."""

    label: Name
    material: Material
    colour_name: Name | None = None
    colour_hex: ShortText | None = None
    brand: Name | None = None
    finish: Name | None = None
    family: Name | None = None
    lot: Name | None = None
    price: EnteredPrice | None = None
    bought_net_g: FullWeight | None = None
    notes: SpoolNote | None = None

    def to_description(self) -> SpoolDescription:
        return SpoolDescription(**{name: getattr(self, name) for name in SpoolFields.model_fields})


class ReadingRequest(BaseModel):
    """Give ``gross_g`` (the weight on the scale) or ``rough_net_g`` (an estimate), not both."""

    gross_g: EnteredGrams | None = None
    rough_net_g: EnteredGrams | None = None
    tare_g: EmptyWeight | None = None
    measured_at: UtcInstant | None = None

    def to_reading(self) -> NewReading:
        return NewReading(
            gross_g=self.gross_g,
            rough_net_g=self.rough_net_g,
            tare_g=self.tare_g,
            measured_at=self.measured_at,
        )


class AddSpoolRequest(SpoolFields):
    """Without a reading the amount is unknown. ``tare_g`` saves an empty weight without one.

    ``tare_copied_from`` names the similar spool whose empty weight was taken over: a guess.
    """

    reading: ReadingRequest | None = None
    tare_g: EmptyWeight | None = None
    tare_copied_from: Name | None = None

    def to_new_spool(self) -> NewSpool:
        return NewSpool(
            description=self.to_description(),
            reading=None if self.reading is None else self.reading.to_reading(),
            tare_g=self.tare_g,
            tare_copied_from=self.tare_copied_from,
        )


class UpdateSpoolRequest(SpoolFields):
    version: int


class SpoolView(BaseModel):
    """One spool. ``available_g`` is what a plan may use; ``net_g`` can be slightly negative."""

    id: UUID
    code: str
    label: str
    material: str
    colour_name: str | None
    colour_hex: str | None
    brand: str | None
    finish: str | None
    family: str | None
    lot: str | None
    price: Money | None
    bought_net_g: Grams | None
    notes: str | None

    amount_state: AmountState
    gross_g: Grams | None
    tare_g: Grams | None
    saved_tare_g: Grams | None
    tare_is_guess: bool
    tare_copied_from: str | None
    net_g: SignedGrams | None
    reserved_g: Grams
    available_g: Grams | None
    expected_leftover_g: SignedGrams | None
    over_reserved_g: Grams | None
    weighed_holds_g: Grams
    measured_at: UtcInstant | None
    estimated_since_g: SignedGrams
    is_upper_bound: bool
    prints_miss_waste: bool

    simulated: bool
    label_printed_at: UtcInstant | None
    stock_revision: int
    retired_at: UtcInstant | None
    created_at: UtcInstant
    version: int

    @classmethod
    def of(cls, details: SpoolDetails) -> Self:
        values = asdict(details)
        stock = values.pop("stock")
        description = values.pop("description")

        return cls.model_validate({**description, **stock, **values, "id": stock["spool_id"]})


class SpoolSettingsView(_FromService):
    low_stock_g: Grams | None
    weight_old_after_days: int
    version: int


class SpoolSettingsRequest(BaseModel):
    """``low_stock_g`` null turns the low-stock check off. Days left out stay as they are."""

    low_stock_g: Grams | None
    weight_old_after_days: Annotated[int, Field(ge=1, le=365)] | None = None
    version: int


# --- Weigh-ins ----------------------------------------------------------------------------------


class UnconfirmedPrintView(_FromService):
    planned_run_id: UUID | None
    attempt_id: UUID | None
    channel: int | None
    label: str | None


class UsageSuggestionView(_FromService):
    """A proposal: confirm it with the print. Weighing never settles a print by itself."""

    used_g: Grams
    prints: list[UnconfirmedPrintView]
    includes_estimates: bool


class ReadingResultView(_FromService):
    spool_id: UUID
    weigh_in_id: UUID | None
    is_latest: bool
    reading_net_g: Grams | None
    previous_net_g: SignedGrams | None
    delta_g: SignedGrams | None
    net_g: SignedGrams | None
    reserved_g: Grams
    available_g: Grams | None
    over_reserved_g: Grams
    suggestion: UsageSuggestionView | None
    not_counted: NotCountedReason | None


class TareRequest(BaseModel):
    tare_g: EmptyWeight
    reason: LongText | None = None


class RestatedReadingView(_FromService):
    weigh_in_id: UUID
    measured_at: UtcInstant
    gross_g: Grams
    previous_net_g: SignedGrams | None
    net_g: Grams


class TareCorrectionView(_FromService):
    spool_id: UUID
    previous_tare_g: Grams | None
    tare_g: Grams
    readings: list[RestatedReadingView]
    previous_net_g: SignedGrams | None
    net_g: SignedGrams | None


# --- Ledger -------------------------------------------------------------------------------------


class AdjustmentRequest(BaseModel):
    """``grams`` is what was added or thrown away, or for a correction what is really left."""

    kind: EntryKind
    grams: EnteredGrams
    reason: CorrectionNote = ""
    occurred_at: UtcInstant | None = None

    def to_adjustment(self) -> NewAdjustment:
        return NewAdjustment(
            kind=self.kind,
            grams=self.grams,
            reason=self.reason,
            occurred_at=self.occurred_at,
        )


class LedgerStepView(_FromService):
    """``kind`` null: a reading. ``counts``: part of the current balance."""

    id: UUID
    kind: EntryKind | None
    occurred_at: UtcInstant
    recorded_at: UtcInstant
    grams: SignedGrams | None
    balance_g: SignedGrams | None
    counts: bool
    provenance: Provenance
    gross_g: Grams | None
    tare_g: Grams | None
    reason: str | None
    attempt_id: UUID | None
    settlement_number: int | None
    reverses_id: UUID | None


class SpoolReservationView(_FromService):
    planned_run_id: UUID
    channel: int | None
    label: str
    reserved_g: Grams
    estimate_g: Grams
    state: ReservationState
    already_weighed: bool


class BalanceExplanationView(_FromService):
    """Start at ``anchor`` and add ``counted``. The anchor already contains ``contained``."""

    spool_id: UUID
    net_g: SignedGrams | None
    reserved_g: Grams
    available_g: Grams | None
    anchor: LedgerStepView | None
    counted: list[LedgerStepView]
    contained: list[LedgerStepView]
    reservations: list[SpoolReservationView]


# --- Slots --------------------------------------------------------------------------------------


class SlotRequest(BaseModel):
    """``since`` null is now. ``move`` takes the spool out of the slot it is recorded in."""

    printer_id: UUID
    slot_kind: SlotKind
    channel: Annotated[int, Field(ge=1, le=64)] | None = None
    spool_id: UUID | None = None
    since: UtcInstant | None = None
    since_unknown: bool = False
    move: bool = False

    def to_change(self) -> SlotChange:
        return SlotChange(
            printer_id=self.printer_id,
            slot_kind=self.slot_kind,
            channel=self.channel,
            spool_id=self.spool_id,
            since=self.since,
            move=self.move,
            since_unknown=self.since_unknown,
        )


class SlotAssignmentView(_FromService):
    """``spool_id`` null: the slot is empty. A slot that is not listed is unknown."""

    id: UUID
    printer_id: UUID
    slot_kind: SlotKind
    channel: int | None
    spool_id: UUID | None
    loaded_from: UtcInstant
    loaded_until: UtcInstant | None
    since_unknown: bool


class SlotsView(BaseModel):
    printer_id: UUID
    at: UtcInstant
    slots: list[SlotAssignmentView]


class AttemptToReviewView(_FromService):
    attempt_id: UUID
    settlement_number: int
    charged_spool_id: UUID
    grams: Grams | None


class SlotChangeView(_FromService):
    """``attempts_to_review``: confirmed prints charged to a spool that was not loaded after all."""

    changed: bool
    assignment: SlotAssignmentView
    attempts_to_review: list[AttemptToReviewView]
    prints_with_open_lines: list[UUID]


class SlotClearedView(BaseModel):
    changed: bool


# --- Confirmed usage ----------------------------------------------------------------------------


class AttemptCostView(_FromService):
    """``known_cost`` null: unknown. ``complete`` false: a part of the cost is missing."""

    known_cost: Money | None
    complete: bool
    is_minimum: bool


class SettledUsageLineView(_FromService):
    settlement_number: int
    recorded_at: UtcInstant
    superseded_by: int | None
    spool_id: UUID | None
    channel: int | None
    grams: Grams | None
    provenance: Provenance
    after_weigh_in_g: Grams | None
    part_after_unknown: bool
    waste_missing: bool
    estimate_g: Grams | None
    estimate_was_current: bool | None


class AttemptUsageView(_FromService):
    """``complete`` false is "partly settled". ``history`` holds the corrected lines."""

    attempt_id: UUID
    planned_run_id: UUID | None
    settlement_number: int
    simulated: bool
    complete: bool
    lines: list[SettledUsageLineView]
    history: list[SettledUsageLineView]
    cost: AttemptCostView
    total_g: Grams | None
    total_is_minimum: bool
