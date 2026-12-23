"""The weight of the empty spool, in versions, and correcting a wrong one."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.errors import InvalidInputError
from filamentry.core.quantities import format_decimal
from filamentry.spools.administration import RestatedReading, TareCorrection
from filamentry.spools.balance import ZERO
from filamentry.spools.inputs import grams_change, grams_text, not_negative_grams
from filamentry.spools.models import Tare, WeighIn
from filamentry.spools.stock import (
    SpoolBook,
    current_tares,
    load_book,
    lock_spool,
    mark_stock_changed,
)


def add_tare(session: Session, spool_id: UUID, tare_g: Decimal, reason: str | None) -> Tare:
    """Saves the next version of the empty weight. Requires the lock on the spool."""
    not_negative_grams(tare_g, "empty weight")
    previous = current_tares(session, [spool_id]).get(spool_id)
    tare = Tare(
        spool_id=spool_id,
        number=1 if previous is None else previous.number + 1,
        tare_g=tare_g,
        reason=reason,
    )
    session.add(tare)
    session.flush()

    return tare


def preview_tare_correction(session: Session, spool_id: UUID, tare_g: Decimal) -> TareCorrection:
    """Which readings would be restated, and the balance after it. Writes nothing."""
    correction, _ = _restate(session, load_book(session, spool_id), tare_g)

    return correction


def correct_tare(
    session: Session, actor: Actor, spool_id: UUID, tare_g: Decimal, reason: str | None = None
) -> TareCorrection:
    """The empty weight was wrong: restates every reading that used the current version.

    The old version stays stored. The same weight again changes nothing.
    """
    spool = lock_spool(session, spool_id)
    correction, readings = _restate(session, load_book(session, spool_id), tare_g)

    if correction.previous_tare_g == tare_g:
        return correction

    corrected = add_tare(session, spool_id, tare_g, reason)

    for reading in readings:
        reading.tare = corrected
    mark_stock_changed(session, [spool_id])

    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="spool.tare_corrected",
            target_type="spool",
            target_id=spool.id,
            target_label=spool.label,
            summary=(
                f"Corrected the empty weight of {spool.label} to {grams_text(tare_g)};"
                f" {len(readings)} weighing(s) were recalculated."
            ),
            changes={
                "tare_g": grams_change(correction.previous_tare_g, tare_g),
                "net_g": grams_change(correction.previous_net_g, correction.net_g),
            },
        ),
    )

    return correction


def _restate(
    session: Session, book: SpoolBook, tare_g: Decimal
) -> tuple[TareCorrection, list[WeighIn]]:
    not_negative_grams(tare_g, "empty weight")
    spool = book.spool
    current = current_tares(session, [spool.id]).get(spool.id)
    readings: list[WeighIn] = []

    if current is not None:
        readings = list(
            session.scalars(
                select(WeighIn)
                .where(WeighIn.tare_id == current.id)
                .order_by(WeighIn.measured_at, WeighIn.id)
            )
        )

    restated = [_restated(reading, tare_g) for reading in readings]
    latest_change_g = ZERO

    if book.reading is not None and book.reading in readings:
        assert current is not None  # noqa: S101 - otherwise there are no readings
        latest_change_g = current.tare_g - tare_g

    net_g = None if book.balance.net_g is None else book.balance.net_g + latest_change_g
    correction = TareCorrection(
        spool_id=spool.id,
        previous_tare_g=None if current is None else current.tare_g,
        tare_g=tare_g,
        readings=tuple(restated),
        previous_net_g=book.balance.net_g,
        net_g=net_g,
    )

    return correction, readings


def _restated(reading: WeighIn, tare_g: Decimal) -> RestatedReading:
    assert reading.gross_g is not None  # noqa: S101 - only scale readings have a tare

    if reading.gross_g < tare_g:
        raise InvalidInputError(
            f"An earlier weighing of {grams_text(reading.gross_g)} would be less than this empty"
            " weight.",
            code="below_empty_weight",
            context={
                "measured_at": reading.measured_at.isoformat(),
                "gross_g": format_decimal(reading.gross_g),
            },
        )

    return RestatedReading(
        weigh_in_id=reading.id,
        measured_at=reading.measured_at,
        gross_g=reading.gross_g,
        previous_net_g=reading.net_g,
        net_g=reading.gross_g - tare_g,
    )
