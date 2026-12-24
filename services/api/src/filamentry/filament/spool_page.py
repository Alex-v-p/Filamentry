"""One spool: its figures, what is reserved on it, its slots and its history (D4, "One spool")."""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.pagination import Page
from filamentry.filament.listing import needs_weighing
from filamentry.filament.reading import FilamentNow, spool_refs
from filamentry.filament.schemas_amounts import AmountOut, HoldOut
from filamentry.filament.schemas_spool import (
    HistoryLineOut,
    LastPrintOut,
    ObstacleOut,
    SlotStay,
    SpoolPage,
)
from filamentry.filament.why_not_free import prints_in_the_way, why_not_free
from filamentry.spools import service as spools
from filamentry.spools.free_filament_types import Hold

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
        last_print=None if last_print is None else LastPrintOut.model_validate(last_print),
        cannot_be_used_up=ObstacleOut.model_validate(obstacles[0]) if obstacles else None,
        retired_at=now.details[spool_id].retired_at,
    )


def holds_out(session: Session, spool_id: UUID, holds: Sequence[Hold]) -> list[HoldOut]:
    """In plan order as far as the plan says one, each with the other spools of its print."""
    of_print = {
        hold.print_id: [
            one.spool_id
            for one in spools.spools_of_print(session, hold.print_id)
            if one.spool_id is not None and one.spool_id != spool_id
        ]
        for hold in holds
        if hold.print_id is not None
    }
    refs = spool_refs(session, {other for others in of_print.values() for other in others})

    def out(hold: Hold) -> HoldOut:
        others = [] if hold.print_id is None else dict.fromkeys(of_print[hold.print_id])
        found = [refs[other] for other in others if other in refs]

        return HoldOut.model_validate(hold).model_copy(update={"other_spools": found})

    return [out(hold) for hold in holds]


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


def spool_history(
    session: Session, spool_id: UUID, *, limit: int, offset: int
) -> Page[HistoryLineOut]:
    lines, total = spools.spool_history(session, spool_id, limit=limit, offset=offset)
    refs = spool_refs(session, {line.other_spool_id for line in lines if line.other_spool_id})

    return Page(
        items=[
            HistoryLineOut.model_validate(line).model_copy(
                update={
                    "other_spool": None
                    if line.other_spool_id is None
                    else refs.get(line.other_spool_id)
                }
            )
            for line in lines
        ],
        total=total,
        limit=limit,
        offset=offset,
    )
