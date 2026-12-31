"""Locking spools and giving out their stock. Everything that changes one goes through
``lock_spools``."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.listeners import announce
from filamentry.core.quantities import format_decimal
from filamentry.spools.books import SpoolBook
from filamentry.spools.contracts import AmountState, SpoolStock
from filamentry.spools.models import Spool, Tare


@dataclass(frozen=True)
class StockChanged:
    """Announced after a change of what is on these spools, or free there."""

    spool_ids: frozenset[UUID]


def lock_spools(session: Session, spool_ids: Iterable[UUID]) -> dict[UUID, Spool]:
    """Locks the spools until the transaction ends, always in the same order.

    Two requests about the same spools therefore run one after the other and cannot deadlock, and
    everything read after this call is current.
    """
    wanted = sorted(set(spool_ids))
    rows = session.scalars(
        select(Spool)
        .where(Spool.id.in_(wanted))
        .order_by(Spool.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    spools = {spool.id: spool for spool in rows}

    if len(spools) != len(wanted):
        raise NotFoundError("This spool does not exist.", code="spool_not_found")

    return spools


def lock_spool(session: Session, spool_id: UUID) -> Spool:
    return lock_spools(session, [spool_id])[spool_id]


def lock_spools_in_use(session: Session, besides: Iterable[UUID] = ()) -> dict[UUID, Spool]:
    """For a change that can touch any spool, such as what is in a slot during a print."""
    in_use = session.scalars(select(Spool.id).where(Spool.retired_at.is_(None))).all()

    return lock_spools(session, {*in_use, *besides})


def refuse_retired(spool: Spool) -> None:
    if spool.retired_at is not None:
        raise ConflictError(f"{spool.label} is retired. Restore it first.", code="spool_retired")


def mark_stock_changed(session: Session, spool_ids: Iterable[UUID]) -> None:
    """Makes previews that were based on the old stock recognisable as outdated.

    A direct update, so the owner's edit version stays the same: a print that is settled must not
    make an open edit form fail.
    """
    changed = frozenset(spool_ids)
    session.flush()
    session.execute(
        update(Spool)
        .where(Spool.id.in_(changed))
        .values(stock_revision=Spool.stock_revision + 1, updated_at=Spool.updated_at)
        .execution_options(synchronize_session=False)
    )
    announce(session, StockChanged(changed))


def current_tares(session: Session, spool_ids: Iterable[UUID]) -> dict[UUID, Tare]:
    rows = session.scalars(
        select(Tare)
        .where(Tare.spool_id.in_(set(spool_ids)), Tare.undone_at.is_(None))
        .ext(distinct_on(Tare.spool_id))
        .order_by(Tare.spool_id, Tare.number.desc())
    )

    return {row.spool_id: row for row in rows}


def to_stock(book: SpoolBook) -> SpoolStock:
    spool = book.spool
    free = book.free

    return SpoolStock(
        spool_id=spool.id,
        label=spool.label,
        material=spool.material,
        colour_name=spool.colour_name,
        colour_hex=spool.colour_hex,
        brand=spool.brand,
        finish=spool.finish,
        amount_state=AmountState(free.certainty.value),
        net_g=free.net_g,
        reserved_g=free.reserved_g,
        available_g=free.new_plates_g,
        measured_at=None if book.reading is None else book.reading.measured_at,
        estimated_since_g=free.estimated_since_g,
        stock_revision=spool.stock_revision,
        code=spool.code,
        family=spool.family,
        retired=spool.retired_at is not None,
        simulated=spool.simulated,
        is_upper_bound=free.is_upper_bound,
        prints_miss_waste=free.prints_miss_waste,
    )


def refuse_other_kind(spool: Spool, *, simulated: bool) -> None:
    """Demo prints use sample spools only and the owner's prints the owner's own (D0)."""
    if spool.simulated == simulated:
        return

    if simulated:
        raise ConflictError(
            "This is a demo print. It can't change your own spools.", code="demo_print_own_spool"
        )

    raise ConflictError(
        "This is a sample spool. Your own prints can't use it.", code="own_print_demo_spool"
    )


def refuse_too_little(books: Mapping[UUID, SpoolBook], needed: Mapping[UUID, Decimal]) -> None:
    """Every spool must have this much for new plates. Names each short one and by how much."""
    unknown = [books[spool_id].spool for spool_id in needed if books[spool_id].free.net_g is None]

    if unknown:
        raise ConflictError(
            f"Nobody knows how much is left on {unknown[0].label}. Weigh it first.",
            code="amount_unknown",
            context={"spool_ids": [str(spool.id) for spool in unknown]},
        )

    short = {
        books[spool_id].spool: grams - available_g
        for spool_id, grams in needed.items()
        if grams > (available_g := books[spool_id].free.new_plates_g or Decimal(0))
    }

    if short:
        named = ", ".join(
            f"{spool.label} is {format_decimal(grams)} g short" for spool, grams in short.items()
        )
        raise ConflictError(
            f"There is not enough filament: {named}.",
            code="not_enough_filament",
            context={
                "shortfalls": [
                    {
                        "spool_id": str(spool.id),
                        "label": spool.label,
                        "short_g": format_decimal(grams),
                    }
                    for spool, grams in short.items()
                ]
            },
        )
