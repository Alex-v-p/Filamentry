"""One spool: its figures, what is reserved on it and its slots (D4, "One spool")."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.filament.holds import holds_out
from filamentry.filament.listing import needs_weighing
from filamentry.filament.obstacles import obstacle_out
from filamentry.filament.reading import FilamentNow
from filamentry.filament.schemas_spool import (
    LastPrintOut,
    SlotStay,
    SpoolPage,
)
from filamentry.filament.why_not_free import prints_in_the_way, why_not_free
from filamentry.spools import service as spools
from filamentry.spools.administration import LastPrintCost
from filamentry.spools.schemas import AmountOut

# STOPGAP(cost-export): ``spools.service`` doesn't hand out the cost rules yet.
from filamentry.spools.usage_report import in_cents

_EVER = datetime.min.replace(tzinfo=UTC)


def spool_page(session: Session, spool_id: UUID) -> SpoolPage:
    now = FilamentNow(session, only=[spool_id])
    free = now.free[spool_id]
    last_print = spools.last_print_cost(session, spool_id)
    obstacles = spools.used_up_obstacles(session, [spool_id])

    return SpoolPage(
        spool=now.ref(spool_id),
        amount=AmountOut.of(free),
        last_weighing=now.last_weighing(spool_id),
        needs_weighing=needs_weighing(free),
        why_not_free=why_not_free(free),
        holds=holds_out(session, spool_id, free.holds),
        prints_in_the_way=prints_in_the_way(session, now),
        slot=now.place_of(spool_id),
        slots=_stays(session, now.places.printer_id, spool_id),
        last_print=None if last_print is None else _last_print_out(last_print),
        cannot_be_used_up=obstacle_out(obstacles[0], free) if obstacles else None,
        can_be_deleted=spools.can_be_deleted(session, spool_id),
        retired_at=now.details[spool_id].retired_at,
    )


def _last_print_out(found: LastPrintCost) -> LastPrintOut:
    return LastPrintOut(
        attempt_id=found.attempt_id,
        label=found.label,
        grams=found.grams,
        cost=None if found.cost is None else in_cents(found.cost),
        cost_exact=found.cost,
        is_minimum=found.is_minimum,
    )


def _stays(session: Session, printer_id: UUID, spool_id: UUID) -> list[SlotStay]:
    """Newest first."""
    ever = spools.slots_during(session, printer_id, _EVER, None)

    return [
        SlotStay(
            slot_kind=one.slot_kind,
            channel=one.channel,
            loaded_from=one.loaded_from,
            loaded_until=one.loaded_until,
            since_unknown=one.since_unknown,
        )
        for one in reversed(ever)
        if one.spool_id == spool_id
    ]
