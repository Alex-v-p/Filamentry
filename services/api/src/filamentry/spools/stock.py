"""Loading and locking spools. Everything that changes a balance goes through ``lock_spools``."""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.quantities import format_decimal
from filamentry.spools.balance import ACTIVE_STATES, ZERO, Balance, calculate_balance
from filamentry.spools.contracts import Settlement, SpoolStock
from filamentry.spools.free_filament_types import FreeFilament
from filamentry.spools.models import LedgerEntry, ReservationRow, Spool, Tare, WeighIn


@dataclass(frozen=True)
class SpoolBook:
    """One spool with the rows its balance follows from. ``entries``: those after ``reading``."""

    spool: Spool
    reading: WeighIn | None
    entries: tuple[LedgerEntry, ...]
    holds: tuple[ReservationRow, ...]
    balance: Balance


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


def refuse_retired(spool: Spool) -> None:
    if spool.retired_at is not None:
        raise ConflictError(f"{spool.label} is retired. Restore it first.", code="spool_retired")


def mark_stock_changed(session: Session, spool_ids: Iterable[UUID]) -> None:
    """Makes previews that were based on the old stock recognisable as outdated.

    A direct update, so the owner's edit version stays the same: a print that is settled must not
    make an open edit form fail.
    """
    session.flush()
    session.execute(
        update(Spool)
        .where(Spool.id.in_(set(spool_ids)))
        .values(stock_revision=Spool.stock_revision + 1, updated_at=Spool.updated_at)
        .execution_options(synchronize_session=False)
    )


def latest_readings(session: Session, spool_ids: Iterable[UUID]) -> dict[UUID, WeighIn]:
    rows = session.scalars(
        select(WeighIn)
        .where(WeighIn.spool_id.in_(set(spool_ids)))
        .ext(distinct_on(WeighIn.spool_id))
        .order_by(WeighIn.spool_id, WeighIn.measured_at.desc(), WeighIn.id.desc())
        .execution_options(populate_existing=True)
    )

    return {row.spool_id: row for row in rows}


def current_tares(session: Session, spool_ids: Iterable[UUID]) -> dict[UUID, Tare]:
    rows = session.scalars(
        select(Tare)
        .where(Tare.spool_id.in_(set(spool_ids)))
        .ext(distinct_on(Tare.spool_id))
        .order_by(Tare.spool_id, Tare.number.desc())
    )

    return {row.spool_id: row for row in rows}


def load_books(session: Session, spool_ids: Iterable[UUID]) -> dict[UUID, SpoolBook]:
    """The current books of these spools; unknown IDs are left out. Four queries in total."""
    wanted = set(spool_ids)
    spools = session.scalars(
        select(Spool)
        .where(Spool.id.in_(wanted))
        .order_by(Spool.code)
        .execution_options(populate_existing=True)
    ).all()
    readings = latest_readings(session, wanted)

    latest_measured_at = (
        select(func.max(WeighIn.measured_at))
        .where(WeighIn.spool_id == LedgerEntry.spool_id)
        .correlate(LedgerEntry)
        .scalar_subquery()
    )
    entries: dict[UUID, list[LedgerEntry]] = defaultdict(list)
    holds: dict[UUID, list[ReservationRow]] = defaultdict(list)

    for entry in session.scalars(
        select(LedgerEntry)
        .where(
            LedgerEntry.spool_id.in_(wanted),
            or_(latest_measured_at.is_(None), LedgerEntry.occurred_at > latest_measured_at),
        )
        .order_by(LedgerEntry.occurred_at, LedgerEntry.id)
    ):
        entries[entry.spool_id].append(entry)

    for hold in session.scalars(
        select(ReservationRow)
        .where(ReservationRow.spool_id.in_(wanted), ReservationRow.state.in_(ACTIVE_STATES))
        .order_by(ReservationRow.id)
        .execution_options(populate_existing=True)
    ):
        holds[hold.spool_id].append(hold)

    return {
        spool.id: SpoolBook(
            spool=spool,
            reading=readings.get(spool.id),
            entries=tuple(entries[spool.id]),
            holds=tuple(holds[spool.id]),
            balance=calculate_balance(readings.get(spool.id), entries[spool.id], holds[spool.id]),
        )
        for spool in spools
    }


def free_filament(
    session: Session,
    spool_ids: Iterable[UUID] | None = None,
    *,
    if_settled: Sequence[Settlement] = (),
    demo_now: datetime | None = None,
) -> dict[UUID, FreeFilament]:
    """What is on each spool, what holds it and what is free, by the one rule.

    ``spool_ids`` None: every spool in use. ``if_settled`` answers as if these had been saved, one
    after the other, and leaves nothing behind; it raises what saving would raise. ``demo_now`` is
    the clock of the recorded demo. Without it, sample spools never have an old reading.
    """
    raise NotImplementedError


def load_book(session: Session, spool_id: UUID) -> SpoolBook:
    book = load_books(session, [spool_id]).get(spool_id)

    if book is None:
        raise NotFoundError("This spool does not exist.", code="spool_not_found")

    return book


def to_stock(book: SpoolBook) -> SpoolStock:
    spool = book.spool
    balance = book.balance

    return SpoolStock(
        spool_id=spool.id,
        label=spool.label,
        material=spool.material,
        colour_name=spool.colour_name,
        colour_hex=spool.colour_hex,
        brand=spool.brand,
        finish=spool.finish,
        amount_state=balance.amount_state,
        net_g=balance.net_g,
        reserved_g=balance.reserved_g,
        available_g=balance.available_g,
        measured_at=None if book.reading is None else book.reading.measured_at,
        estimated_since_g=balance.estimated_since_g,
        stock_revision=spool.stock_revision,
        code=spool.code,
        family=spool.family,
        retired=spool.retired_at is not None,
        simulated=spool.simulated,
    )


def refuse_over_allocation(books: Mapping[UUID, SpoolBook]) -> None:
    """Every spool must carry its reservations. Names each short spool and by how much."""
    unknown = [book.spool for book in books.values() if book.balance.net_g is None and book.holds]

    if unknown:
        raise ConflictError(
            f"Nobody knows how much is left on {unknown[0].label}. Weigh it first.",
            code="amount_unknown",
            context={"spool_ids": [str(spool.id) for spool in unknown]},
        )

    short = {
        book.spool: shortfall
        for book in books.values()
        if (shortfall := book.balance.over_reserved_g or ZERO) > 0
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
