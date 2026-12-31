"""Loading and locking the reservations of planned runs.

``held -> awaiting_settlement -> consumed | released``, or ``held -> released``. Lock order in the
whole module: attempt, planned runs, slots, spools.
"""

from collections.abc import Iterable, Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.spools.contracts import ReservationLine
from filamentry.spools.history_reservation_text import HeldFilament
from filamentry.spools.models import ReservationRow, Spool


def lock_runs(session: Session, planned_run_ids: Iterable[UUID]) -> None:
    """Reservations of a run change one request at a time. Take this before any spool lock."""
    for run_id in sorted(set(planned_run_ids)):
        session.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended(f"spools.run:{run_id}", 0)))
        )


def rows_of_runs(session: Session, planned_run_ids: Iterable[UUID]) -> Sequence[ReservationRow]:
    return session.scalars(
        select(ReservationRow)
        .where(ReservationRow.planned_run_id.in_(set(planned_run_ids)))
        .order_by(ReservationRow.id)
        .execution_options(populate_existing=True)
    ).all()


def to_line(row: ReservationRow) -> ReservationLine:
    return ReservationLine(
        planned_run_id=row.planned_run_id,
        spool_id=row.spool_id,
        channel=row.channel,
        reserved_g=row.reserved_g,
        estimate_g=row.estimate_g,
        estimate_provenance=Provenance(row.estimate_provenance),
        label=row.label,
        simulated=row.simulated,
        waste_missing=row.waste_missing,
    )


def held_filament(session: Session, rows: Iterable[ReservationRow]) -> list[HeldFilament]:
    """The reservations as the history names them."""
    found = list(rows)
    spool_ids = {row.spool_id for row in found}
    spools = {
        spool.id: spool for spool in session.scalars(select(Spool).where(Spool.id.in_(spool_ids)))
    }

    return [
        HeldFilament(
            planned_run_id=row.planned_run_id,
            label=row.label,
            spool=spools[row.spool_id],
            channel=row.channel,
            grams=row.reserved_g,
        )
        for row in found
    ]
