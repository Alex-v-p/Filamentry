"""What the spools module has of the demo data: counting it and taking it away.

No history entry: the demo module writes one for loading and removing as a whole.

A demo print uses sample spools and the owner's own print uses the owner's own, so what goes and
what stays normally never touch. Where they do after all, the owner's side wins: a sample spool that
is in the usage of an own print becomes the owner's, and a change of an own spool stays in its
ledger without the demo print that made it.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, delete, func, or_, select, update
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.spools.models import (
    AttemptUsage,
    LedgerEntry,
    RepeatedConfirmation,
    ReservationRow,
    SettlementLine,
    SettlementRow,
    SlotColour,
    SlotInterval,
    Spool,
    Tare,
    WeighIn,
)


@dataclass(frozen=True)
class DemoSpools:
    spools: int
    own_spools: int


@dataclass(frozen=True)
class AddedToSpool:
    """What the owner added to a sample spool. It goes with that spool."""

    spool_id: UUID
    label: str
    code: str
    weighings: int
    has_note: bool
    has_price: bool


def has_own_spools(session: Session) -> bool:
    """A used up one still counts."""
    return session.scalar(select(Spool.id).where(Spool.simulated.is_(False)).limit(1)) is not None


def count_demo(session: Session) -> DemoSpools:
    counts = dict(
        session.execute(select(Spool.simulated, func.count()).group_by(Spool.simulated)).all()
    )

    return DemoSpools(spools=counts.get(True, 0), own_spools=counts.get(False, 0))


def sample_spool_ids(session: Session) -> list[UUID]:
    """Used up ones too."""
    return list(session.scalars(select(Spool.id).where(Spool.simulated).order_by(Spool.id)))


def added_by_owner(session: Session, since: datetime) -> list[AddedToSpool]:
    """Since the demo data was loaded. The sample spools come without a note and a price."""
    weighings = dict(
        session.execute(
            select(WeighIn.spool_id, func.count())
            .join(Spool, Spool.id == WeighIn.spool_id)
            .where(Spool.simulated, WeighIn.created_at > since, WeighIn.undone_at.is_(None))
            .group_by(WeighIn.spool_id)
        ).all()
    )
    spools = session.scalars(select(Spool).where(Spool.simulated).order_by(Spool.code))
    added = [
        AddedToSpool(
            spool_id=spool.id,
            label=spool.label,
            code=spool.code,
            weighings=weighings.get(spool.id, 0),
            has_note=bool(spool.notes),
            has_price=spool.price is not None,
        )
        for spool in spools
    ]

    return [one for one in added if one.weighings or one.has_note or one.has_price]


def remove_demo(session: Session, demo_printer_ids: Collection[UUID]) -> set[UUID]:
    """After the planner freed its reservations, and before the printer module removes its prints.

    Returns the demo printers that an own spool was in: their row is still needed for its history.
    """
    _keep_what_the_owner_used(session)
    spools = select(Spool.id).where(Spool.simulated)
    still_named = _remove_slots(session, demo_printer_ids)
    _remove_usage(session)

    session.execute(
        delete(ReservationRow).where(
            or_(ReservationRow.simulated, ReservationRow.spool_id.in_(spools))
        )
    )

    # A weighing points at its empty weight, so it goes first.
    for table in (WeighIn, Tare):
        session.execute(delete(table).where(table.spool_id.in_(spools)))

    session.execute(delete(Spool).where(Spool.simulated))
    session.expire_all()

    return still_named


def _keep_what_the_owner_used(session: Session) -> None:
    of_own_prints = (
        select(SettlementLine.spool_id)
        .join(AttemptUsage, AttemptUsage.attempt_id == SettlementLine.attempt_id)
        .where(AttemptUsage.simulated.is_(False), SettlementLine.spool_id.is_not(None))
    )
    held_for_own_prints = select(ReservationRow.spool_id).where(
        ReservationRow.simulated.is_(False), ReservationRow.closed_at.is_(None)
    )
    session.execute(
        update(Spool)
        .where(Spool.simulated, or_(Spool.id.in_(of_own_prints), Spool.id.in_(held_for_own_prints)))
        .values(simulated=False)
    )


def _remove_slots(session: Session, demo_printer_ids: Collection[UUID]) -> set[UUID]:
    spools = select(Spool.id).where(Spool.simulated)
    in_demo_printer = SlotInterval.printer_id.in_(demo_printer_ids)

    session.execute(
        delete(SlotInterval).where(
            or_(SlotInterval.spool_id.in_(spools), and_(in_demo_printer, _holds_nothing()))
        )
    )
    # An own spool isn't in a printer that is gone. That it was there stays in its history.
    now = utc_now()
    session.execute(delete(SlotInterval).where(in_demo_printer, SlotInterval.loaded_from >= now))
    session.execute(
        update(SlotInterval)
        .where(in_demo_printer, SlotInterval.loaded_until.is_(None))
        .values(loaded_until=now)
    )
    session.execute(delete(SlotColour).where(SlotColour.spool_id.in_(spools)))
    session.execute(delete(SlotColour).where(SlotColour.printer_id.in_(demo_printer_ids)))

    return set(session.scalars(select(SlotInterval.printer_id).where(in_demo_printer).distinct()))


def _holds_nothing() -> ColumnElement[bool]:
    return SlotInterval.spool_id.is_(None)


def _remove_usage(session: Session) -> None:
    spools = select(Spool.id).where(Spool.simulated)
    demo_prints = select(AttemptUsage.attempt_id).where(AttemptUsage.simulated)
    goes = or_(SettlementLine.attempt_id.in_(demo_prints), SettlementLine.spool_id.in_(spools))
    lines = select(SettlementLine.id).where(goes)

    session.execute(delete(LedgerEntry).where(LedgerEntry.spool_id.in_(spools)))
    # What is left is on an own spool, whose amount may not change.
    session.execute(
        update(LedgerEntry)
        .where(LedgerEntry.settlement_line_id.in_(lines))
        .values(settlement_line_id=None)
    )
    session.execute(delete(SettlementLine).where(goes))

    for table in (RepeatedConfirmation, SettlementRow):
        session.execute(delete(table).where(table.attempt_id.in_(demo_prints)))

    # A weighing of an own spool that names one of these still reads it.
    named = (
        select(WeighIn.during_attempt_id)
        .join(Spool, Spool.id == WeighIn.spool_id)
        .where(Spool.simulated.is_(False), WeighIn.during_attempt_id.is_not(None))
    )
    session.execute(
        delete(AttemptUsage).where(AttemptUsage.simulated, AttemptUsage.attempt_id.not_in(named))
    )
