"""The spools that a new print of a model may use, as the material check wants them."""

from dataclasses import dataclass
from decimal import Decimal

from filamentry.planner.contracts import PrintRef, SlotRef, SpoolRef
from filamentry.spools.contracts import SlotKind


@dataclass(frozen=True)
class SpoolOnHand:
    """One spool that a new print of the model may use. Grams are what new plates can get."""

    ref: SpoolRef
    material: str
    colour_name: str | None
    # What is certainly free for a new plate. None: it was never weighed.
    free_g: Decimal | None
    # The most that can be free once the print that holds it is settled. The same as ``free_g``
    # without such a print; None: unknown.
    at_most_g: Decimal | None
    is_loaded: bool = False
    used_by: PrintRef | None = None

    @property
    def is_never_weighed(self) -> bool:
        return self.at_most_g is None

    @property
    def can_be_used_now(self) -> bool:
        return self.used_by is None and self.free_g is not None


@dataclass(frozen=True)
class OnHand:
    spools: tuple[SpoolOnHand, ...]
    # In slot order, the spool holder last.
    unknown_slots: tuple[SlotRef, ...] = ()
    loaded_only: bool = False
    # The printer never said which slots it has, so any number of spools can be in one.
    has_unreported_slots: bool = False

    @property
    def first_unknown_slot(self) -> SlotRef | None:
        if self.has_unreported_slots:
            return SlotRef(SlotKind.UNKNOWN, None)

        return self.unknown_slots[0] if self.unknown_slots else None
