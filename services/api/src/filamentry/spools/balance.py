"""The arithmetic of a balance. Pure: works on loaded rows and reads no database.

Balance = the latest reading + every entry that took effect after it. Reserved filament is still
on the spool, so it lowers only what is available.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from filamentry.core.signals import Provenance
from filamentry.spools.contracts import AmountState, ReservationState
from filamentry.spools.models import LedgerEntry, ReservationRow, WeighIn

ZERO = Decimal(0)

ACTIVE_STATES = (ReservationState.HELD, ReservationState.AWAITING_SETTLEMENT)

# A weight, or grams the owner typed. All other usage is an estimate.
_CONFIRMED_AMOUNTS = (Provenance.MEASURED, Provenance.MANUAL)


@dataclass(frozen=True)
class Balance:
    amount_state: AmountState
    net_g: Decimal | None
    reserved_g: Decimal
    # The same reservations without their margin.
    reserved_estimate_g: Decimal
    weighed_holds_g: Decimal
    estimated_since_g: Decimal

    @property
    def available_g(self) -> Decimal | None:
        return None if self.net_g is None else max(self.net_g - self.reserved_g, ZERO)

    @property
    def over_reserved_g(self) -> Decimal | None:
        """How far the reservations exceed what is left. Nothing reserved is never short."""
        if self.net_g is None:
            return None

        return max(self.reserved_g - max(self.net_g, ZERO), ZERO)

    @property
    def expected_leftover_g(self) -> Decimal | None:
        return None if self.net_g is None else self.net_g - self.reserved_estimate_g


def is_contained(occurred_at: datetime, reading: WeighIn | None) -> bool:
    """Whether the scale has already seen a change that took effect at this time."""
    return reading is not None and occurred_at <= reading.measured_at


def is_already_weighed(hold: ReservationRow, reading: WeighIn | None) -> bool:
    """The print certainly ended before the reading, so its unconfirmed usage is in it."""
    return (
        hold.state == ReservationState.AWAITING_SETTLEMENT
        and hold.ended_by is not None
        and is_contained(hold.ended_by, reading)
    )


def calculate_balance(
    reading: WeighIn | None, entries: Iterable[LedgerEntry], holds: Sequence[ReservationRow]
) -> Balance:
    """``entries`` may include older ones; those are left out here."""
    counted = [entry for entry in entries if not is_contained(entry.occurred_at, reading)]
    open_holds = [hold for hold in holds if not is_already_weighed(hold, reading)]
    weighed_holds = [hold for hold in holds if is_already_weighed(hold, reading)]

    change_g = sum((entry.grams for entry in counted), ZERO)
    estimated_g = sum(
        (entry.grams for entry in counted if entry.provenance not in _CONFIRMED_AMOUNTS), ZERO
    )

    return Balance(
        amount_state=AmountState.UNKNOWN if reading is None else reading.amount_state,
        net_g=None if reading is None else (reading.net_g or ZERO) + change_g,
        reserved_g=sum((hold.reserved_g for hold in open_holds), ZERO),
        reserved_estimate_g=sum((hold.estimate_g for hold in open_holds), ZERO),
        weighed_holds_g=sum((hold.reserved_g for hold in weighed_holds), ZERO),
        estimated_since_g=-estimated_g,
    )
