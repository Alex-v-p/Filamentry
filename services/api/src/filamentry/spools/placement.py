"""Where confirmed usage stands in the history of its spool, compared with the weigh-ins."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.spools.books import readings_of, to_anchor
from filamentry.spools.contracts import UsageLine
from filamentry.spools.free_filament_order import Order, judge
from filamentry.spools.free_filament_types import PrintOnSpool
from filamentry.spools.models import AttemptUsage, Spool
from filamentry.spools.print_facts import SpoolReadings, with_answers
from filamentry.spools.print_rows import load_prints, stretch_of, uses_of
from filamentry.spools.print_spools import certain_spools


@dataclass(frozen=True)
class PlacedUsage:
    """Grams that came off between two moments."""

    grams: Decimal
    began_at: datetime | None
    occurred_at: datetime


@dataclass(frozen=True)
class PlacedLine:
    """``split_at``: the weigh-in that the part after it is about. Without grams: no entries."""

    began_at: datetime | None
    split_at: datetime | None
    entries: tuple[PlacedUsage, ...]


@dataclass(frozen=True)
class Placement:
    """One confirmed print, with its spools and what is known about each."""

    attempt: AttemptUsage
    joined_at: Mapping[UUID, datetime | None]
    readings: Mapping[UUID, SpoolReadings]

    def began_at(self, spool_id: UUID) -> datetime | None:
        """When this spool joined: the start of the print, or the swap."""
        return self.joined_at.get(spool_id, self.attempt.started_at)

    def order_of(self, spool_id: UUID) -> Order:
        """The print compared with the last amount of this spool."""
        readings = self.readings[spool_id]
        on_spool = PrintOnSpool(
            print_id=self.attempt.attempt_id,
            label=None,
            began_at=self.began_at(spool_id),
            seen_running_until=self.attempt.ended_after,
            ended_by=self.attempt.effective_at,
        )

        return judge(with_answers(on_spool, readings), to_anchor(readings.anchor)).order

    def place(self, usage: UsageLine, spool: Spool) -> PlacedLine:
        """The entries for one line. A weigh-in during the print splits them where that is known.

        What the weigh-ins already contain is not decided here but at every read, so undoing one
        later gives the right amount by itself.

        Raises ConflictError (``weigh_in_during_print``) when a weigh-in fell during the print, or
        may have, and the line doesn't say what came off after it.
        """
        ended_at = self.attempt.effective_at
        assert ended_at is not None  # noqa: S101 - set at the first settlement
        began_at = self.began_at(spool.id)
        order = self.order_of(spool.id)
        anchor = self.readings[spool.id].anchor
        after_g = usage.after_weigh_in_g

        if anchor is not None and order is Order.AROUND_ANCHOR and after_g is not None:
            before_g = None if usage.grams is None else usage.grams - after_g
            parts = [
                PlacedUsage(before_g or Decimal(0), began_at, anchor.place_at),
                PlacedUsage(after_g, anchor.place_at, ended_at),
            ]

            return PlacedLine(began_at, anchor.place_at, tuple(p for p in parts if p.grams > 0))

        if usage.grams is None and after_g is not None and order is Order.AFTER_ANCHOR:
            raise ConflictError(
                f"{spool.label} wasn't weighed during this print. Check the print again.",
                code="weigh_in_not_during_print",
                context={"spool_id": str(spool.id)},
            )

        if not usage.grams:
            return PlacedLine(began_at, None, ())

        if anchor is not None and order is Order.AROUND_ANCHOR and not usage.part_after_unknown:
            raise ConflictError(
                f"{spool.label} was weighed while this print may have been running. How much of the"
                " filament was used after that weighing?",
                code="weigh_in_during_print",
                context={
                    "spool_id": str(spool.id),
                    "weighed_at": anchor.measured_at.isoformat(),
                },
            )

        return PlacedLine(began_at, None, (PlacedUsage(usage.grams, began_at, ended_at),))


def load_placement(
    session: Session, attempt: AttemptUsage, spool_ids: Collection[UUID]
) -> Placement:
    """Requires the times of the attempt as they are confirmed, and the locks on the spools."""
    rows = load_prints(session, [AttemptUsage.attempt_id == attempt.attempt_id])
    joined_at: dict[UUID, datetime | None] = {}

    if attempt.uses is not None:
        for use in uses_of(attempt):
            found = certain_spools(
                use, stretch_of(attempt), rows.slots_of(attempt), rows.stock_for(attempt)
            )
            joined_at |= {
                spool.spool_id: spool.began_at for spool in found.spools if spool.joined_during
            }

    return Placement(attempt, joined_at, readings_of(session, spool_ids))
