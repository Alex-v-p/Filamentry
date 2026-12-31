"""Request and response shapes of the spools routes. Grams travel as strings such as "12.5"."""

from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, WithJsonSchema, field_validator

from filamentry.core.quantities import Grams, SignedGrams, UtcInstant
from filamentry.core.signals import Provenance
from filamentry.core.text import StorableText, visible_text
from filamentry.spools.administration import (
    EntryKind,
    NewAdjustment,
    NewReading,
    NewSpool,
    SpoolDescription,
    SpoolDetails,
)
from filamentry.spools.contracts import AmountState, ReservationState, SlotKind
from filamentry.spools.free_filament_types import AmountCertainty, FreeFilament, FreeUnknownUntil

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


# --- What is on a spool -------------------------------------------------------------------------


class AmountOut(_FromService):
    """Unrounded. ``free_g`` is for the owner; a new plate can only use ``new_plates_g``.

    ``free_g`` null on a known amount: ``free_unknown_until`` says when it can be told.
    ``short_g`` above 0: that much too little for what is reserved.
    """

    certainty: AmountCertainty
    net_g: SignedGrams | None
    is_upper_bound: bool
    estimated_since_g: SignedGrams
    reserved_g: Grams
    listed_g: Grams
    free_g: Grams | None
    free_unknown_until: FreeUnknownUntil | None
    new_plates_g: Grams | None
    short_g: Grams | None
    short_is_at_least: bool
    expected_left_g: SignedGrams | None
    estimated_use_g: Grams | None
    extra_held_g: SignedGrams | None
    uncounted_weighing_is_reason: bool
    amount_misses_waste: bool
    reserved_misses_waste: bool
    prints_miss_waste: bool

    @classmethod
    def of(cls, free: FreeFilament) -> Self:
        return cls.model_validate(free)


# --- Spools -------------------------------------------------------------------------------------


class SpoolFields(BaseModel):
    """What the owner says about a spool. Colour is separate from material."""

    label: Name | None = None
    material: Material | None = None
    colour_name: Name | None = None
    colour_hex: ShortText | None = None
    brand: Name | None = None
    finish: Name | None = None
    family: Name | None = None
    lot: Name | None = None
    price: EnteredPrice | None = None
    bought_net_g: FullWeight | None = None
    notes: SpoolNote | None = None

    @field_validator("label", "material")
    @classmethod
    def visible_or_unknown(cls, value: str | None) -> str | None:
        if value is not None and not visible_text(value):
            raise ValueError("Enter visible text or leave this field blank.")
        return value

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
            retain_uncounted=True,
        )


class AddSpoolRequest(SpoolFields):
    """Without a reading the amount is unknown. ``tare_g`` saves an empty weight without one.

    ``tare_copied_from`` names the similar spool whose empty weight was taken over: a guess.
    """

    reading: ReadingRequest | None = None
    tare_g: EmptyWeight | None = None
    tare_copied_from: Name | None = None

    def to_new_spool(self) -> NewSpool:
        reading = self.reading
        tare = self.tare_g
        if reading and reading.gross_g is None and reading.rough_net_g is None:
            if reading.tare_g is not None and tare is None:
                tare = reading.tare_g
                reading = None
            elif reading.tare_g is None:
                reading = None

        return NewSpool(
            description=self.to_description(),
            reading=None if reading is None else reading.to_reading(),
            tare_g=tare,
            tare_copied_from=self.tare_copied_from,
        )


class UpdateSpoolRequest(SpoolFields):
    version: int
    reading: ReadingRequest | None = None
    override_tokens: list[str] = []

    def edits(self, previous: SpoolDescription) -> SpoolDescription:
        changes = self.model_dump(include=set(SpoolFields.model_fields), exclude_unset=True)

        return SpoolDescription(**{**asdict(previous), **changes})


class SpoolView(BaseModel):
    """One spool. ``available_g`` is what a plan may use; ``net_g`` can be slightly negative."""

    id: UUID
    code: str
    label: str
    material: str | None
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
    remaining_g: Grams | None = None
    discrepancy_g: Grams | None = None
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
    def of(cls, details: SpoolDetails, *, event_id: UUID | None = None) -> Self:
        values = asdict(details)
        values["remaining_g"] = details.stock.remaining_g
        values["discrepancy_g"] = details.stock.discrepancy_g
        values["event_id"] = event_id
        stock = values.pop("stock")
        description = values.pop("description")

        return cls.model_validate({**description, **stock, **values, "id": stock["spool_id"]})


class SavedSpoolView(SpoolView):
    event_id: UUID | None = None


class SpoolSettingsView(_FromService):
    low_stock_g: Grams | None
    weight_old_after_days: int
    version: int


class SpoolSettingsRequest(BaseModel):
    """``low_stock_g`` null turns the low-stock check off. After how many days a weight is old is
    saved with the settings of the planner."""

    low_stock_g: Grams | None
    version: int


# --- Empty weight -------------------------------------------------------------------------------


class TareRequest(BaseModel):
    tare_g: EmptyWeight
    reason: LongText | None = None


class RestatedReadingView(_FromService):
    weigh_in_id: UUID
    measured_at: UtcInstant
    gross_g: Grams
    previous_net_g: SignedGrams | None
    net_g: Grams | None


class TareCorrectionView(_FromService):
    spool_id: UUID
    previous_tare_g: Grams | None
    tare_g: Grams
    readings: list[RestatedReadingView]
    previous_net_g: SignedGrams | None
    net_g: SignedGrams | None
    after: AmountOut
    event_id: UUID | None


# --- Ledger -------------------------------------------------------------------------------------


class AdjustmentRequest(BaseModel):
    """``grams`` is what was added or thrown away. A wrong number is corrected by weighing the spool
    or typing what is left (``filament``)."""

    kind: EntryKind
    grams: EnteredGrams
    reason: CorrectionNote = ""
    occurred_at: UtcInstant | None = None

    def to_adjustment(self, place_at: datetime | None) -> NewAdjustment:
        """``place_at``: only for a sample spool, its place on the clock of the recording."""
        return NewAdjustment(
            kind=self.kind,
            grams=self.grams,
            reason=self.reason,
            occurred_at=self.occurred_at,
            place_at=place_at,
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


# --- Confirmed usage ----------------------------------------------------------------------------


class AttemptCostView(_FromService):
    """``known_cost`` null: unknown. ``complete`` false: a part of the cost is missing."""

    known_cost: Money | None
    complete: bool
    is_minimum: bool


class SettledUsageLineView(_FromService):
    line_id: UUID
    settlement_number: int
    recorded_at: UtcInstant
    superseded_by: int | None
    spool_id: UUID | None
    channel: int | None
    grams: Grams | None
    provenance: Provenance
    weigh_in_id: UUID | None = None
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
