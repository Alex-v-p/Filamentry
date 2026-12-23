"""When confirmed usage took effect, compared with the latest weigh-in. Pure."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from filamentry.core.errors import ConflictError
from filamentry.spools.contracts import UsageLine


@dataclass(frozen=True)
class PlacedUsage:
    grams: Decimal
    occurred_at: datetime


def place_usage(
    usage: UsageLine,
    *,
    started_at: datetime | None,
    effective_at: datetime,
    weighed_at: datetime | None,
    spool_label: str,
) -> list[PlacedUsage]:
    """The ledger entries for one line. A weigh-in during the print splits the usage in two.

    ``effective_at`` is the latest moment the print can have ended. Usage up to the weigh-in gets
    the weigh-in's own time, so the balance rule "only what came after it counts" keeps holding,
    also after later weigh-ins and corrections.

    Raises ConflictError (``weigh_in_during_print``) when the order is unclear: the weigh-in fell
    during the print or during a telemetry gap, or the start is unknown.
    """
    if not usage.grams:
        return []

    order_is_clear = (
        weighed_at is None
        or effective_at <= weighed_at
        or (started_at is not None and started_at >= weighed_at)
    )

    if weighed_at is None or order_is_clear:
        return [PlacedUsage(usage.grams, effective_at)]

    if usage.after_weigh_in_g is None:
        raise ConflictError(
            f"{spool_label} was weighed while this print may have been running. How much of the"
            " filament was used after that weighing?",
            code="weigh_in_during_print",
            context={"spool_id": str(usage.spool_id), "weighed_at": weighed_at.isoformat()},
        )

    parts = [
        PlacedUsage(usage.grams - usage.after_weigh_in_g, weighed_at),
        PlacedUsage(usage.after_weigh_in_g, effective_at),
    ]

    return [part for part in parts if part.grams > 0]
