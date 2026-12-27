"""One spool: its page, its history and what adding one starts with."""

from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, PlainSerializer, WithJsonSchema

from filamentry.core.quantities import Grams, SignedGrams, UtcInstant
from filamentry.filament.schemas_amounts import (
    FromService,
    HoldOut,
    LastWeighing,
    SlotRefOut,
    SpoolRefOut,
)
from filamentry.filament.why_not_free import PrintInTheWay, WhyNotFree
from filamentry.spools.administration import UsedUpObstacle
from filamentry.spools.contracts import SlotKind
from filamentry.spools.history_contracts import HistoryKind, NotCountedReason
from filamentry.spools.schemas import AmountOut
from filamentry.spools.usage_report import ExactCost

Cost = Annotated[
    Decimal,
    PlainSerializer(lambda value: format(value, ".2f"), return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "format": "decimal", "examples": ["0.28"]}),
]


class LastPrintOut(FromService):
    """What the last confirmed print took from this spool. ``cost`` null: the spool has no price."""

    attempt_id: UUID
    label: str | None
    grams: Grams
    # In whole cents, for a page that shows it as it comes; ``cost_exact`` is not rounded.
    cost: Cost | None
    cost_exact: ExactCost | None
    is_minimum: bool


class ObstacleOut(FromService):
    """Why the spool can't be marked as used up now."""

    obstacle: UsedUpObstacle
    attempt_id: UUID | None
    print_label: str | None
    # Only for ``open_reservations``: what is reserved on the spool, and for which plates.
    reserved_g: Grams | None = None
    plates: list[str] = Field(default_factory=list)


class SlotStay(BaseModel):
    """A time that the spool was in a slot. ``loaded_until`` null: it is there now."""

    slot_kind: SlotKind
    channel: int | None
    loaded_from: UtcInstant
    loaded_until: UtcInstant | None
    since_unknown: bool


class SpoolPage(BaseModel):
    """What the page of a spool shows beside its description, which ``GET /spools/{id}`` has.

    ``slots``: newest first, of the printer that is followed.
    """

    spool: SpoolRefOut
    amount: AmountOut
    last_weighing: LastWeighing | None
    needs_weighing: bool
    why_not_free: WhyNotFree | None
    holds: list[HoldOut]
    prints_in_the_way: list[PrintInTheWay]
    slot: SlotRefOut | None
    slots: list[SlotStay]
    last_print: LastPrintOut | None
    cannot_be_used_up: ObstacleOut | None
    # "Delete for good": a used up spool that no print used.
    can_be_deleted: bool
    retired_at: UtcInstant | None


class HistoryLineOut(FromService):
    """One line of what went on and off. ``change_g`` null: unknown, "0" is "No change"."""

    id: UUID
    kind: HistoryKind
    happened_at: UtcInstant | None
    change_g: SignedGrams | None
    left_g: SignedGrams | None
    left_is_at_most: bool
    used_g: SignedGrams | None
    already_weighed: bool
    gross_g: Grams | None
    tare_g: Grams | None
    tare_is_guess: bool
    previous_tare_g: Grams | None
    previous_net_g: SignedGrams | None
    stated_g: Grams | None
    corrects_amount: bool
    not_counted: NotCountedReason | None
    during_attempt_id: UUID | None
    attempt_id: UUID | None
    print_label: str | None
    is_estimate: bool
    waste_missing: bool
    other_spool: SpoolRefOut | None = None
    note: str | None
    # The entry in Activity that Undo takes back. Null: this line can't be undone.
    undo_event_id: UUID | None = None


class SimilarEmptyWeight(BaseModel):
    """The empty weight of the last added spool of the same kind, to start from. It is a guess."""

    tare_g: Grams
    label: str


class NewSpoolStart(BaseModel):
    """``expected_code`` is only final after saving: another spool can be added in between."""

    name: str | None
    expected_code: str
    empty_weight: SimilarEmptyWeight | None
