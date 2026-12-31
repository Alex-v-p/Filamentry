"""What is on a spool and what is free, as the screens get it. Only the server works out grams."""

from decimal import Decimal
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from filamentry.core.colours import colour_name
from filamentry.core.plan_schemas import PlannedPrintOut
from filamentry.core.quantities import Grams, UtcInstant
from filamentry.core.text import StorableText
from filamentry.printer.contracts import AttemptState
from filamentry.spools.contracts import SlotKind, SpoolStock
from filamentry.spools.free_filament_types import (
    HeldAs,
    HoldPhase,
)

# D4, "Entering grams", "Add a spool" and "Correct the amount".
EnteredGrams = Annotated[Grams, Field(le=9999, decimal_places=2)]
EmptyWeight = Annotated[Grams, Field(le=2000, decimal_places=2)]
CorrectionNote = Annotated[StorableText, Field(max_length=200)]
SpoolName = Annotated[StorableText, Field(max_length=60)]


class FromService(BaseModel):
    """Copies a dataclass of a service field by field."""

    model_config = ConfigDict(from_attributes=True)


class SpoolRefOut(BaseModel):
    """A spool as it is told apart everywhere: by its name and its short code."""

    id: UUID
    code: str | None
    label: str
    material: str | None
    colour_name: str | None
    colour_hex: str | None
    # Only for a spool with a colour code and no name: the name of the nearest swatch, which is
    # what colours are compared by.
    derived_colour_name: str | None
    is_demo: bool

    @classmethod
    def of(cls, stock: SpoolStock) -> Self:
        return cls(
            id=stock.spool_id,
            code=stock.code,
            label=stock.label,
            material=stock.material,
            colour_name=stock.colour_name,
            colour_hex=stock.colour_hex,
            derived_colour_name=None
            if (stock.colour_name or "").strip()
            else colour_name(None, stock.colour_hex),
            is_demo=stock.simulated,
        )


class SlotRefOut(BaseModel):
    slot_kind: SlotKind
    channel: int | None


class HoldOut(FromService):
    """One thing that keeps filament on a spool: a plate of the plan, or a print.

    ``grams`` null: the whole spool. ``counts`` false: still listed until the print is confirmed,
    but a later weighing already saw the loss. ``other_spools``: where the same print is, or was,
    printing from.
    """

    held_as: HeldAs
    phase: HoldPhase
    label: str | None
    grams: Grams | None
    estimate_g: Grams | None
    print_id: UUID | None
    planned_run_id: UUID | None
    channel: int | None
    counts: bool
    is_certain: bool
    waste_missing: bool
    other_spools: list[SpoolRefOut] = []
    # Of the print of this hold. ``result``: what counts, only for a print of a plate of the plan.
    # ``other_phase``: of a plate that prints from another spool, how far that print is.
    started_at: UtcInstant | None = None
    result: AttemptState | None = None
    other_phase: HoldPhase | None = None
    # The plate in the accepted plan, for the rows of "Reserved for your plan". Null: "Not in your
    # plan".
    planned: PlannedPrintOut | None = None


class LastWeighing(BaseModel):
    """The last amount that counts. For a spool that never had one, a weighing that waits.

    ``gross_g`` null: the owner typed the amount. ``is_whole_story``: nothing changed the amount
    since, so "392 less 200 empty" is the number that is shown.
    """

    measured_at: UtcInstant
    gross_g: Grams | None
    tare_g: Grams | None
    tare_is_guess: bool
    during_print: bool
    empty_weight_missing: bool
    is_whole_story: bool


ZERO = Decimal(0)
