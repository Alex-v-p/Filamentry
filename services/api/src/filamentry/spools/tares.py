"""The weight of the empty spool, in versions, and correcting a wrong one."""

from dataclasses import dataclass, field, replace
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.errors import InvalidInputError
from filamentry.core.quantities import format_decimal
from filamentry.spools import history, history_text
from filamentry.spools.administration import RestatedReading, TareCorrection
from filamentry.spools.books import SpoolBook, load_book
from filamentry.spools.inputs import grams_change, grams_text, less_empty_spool, not_negative_grams
from filamentry.spools.models import Tare, WeighIn
from filamentry.spools.savepoints import leaving_nothing
from filamentry.spools.stock import current_tares, lock_spool, mark_stock_changed


def add_tare(
    session: Session,
    spool_id: UUID,
    tare_g: Decimal,
    reason: str | None,
    copied_from: str | None = None,
) -> Tare:
    """Saves the next version of the empty weight. Requires the lock on the spool.

    With the first one, the weighings that waited for it start to count, each from its own time.
    An undone one gets it too, for when it is put back.
    ``copied_from``: it is a guess, taken from this similar spool.
    """
    not_negative_grams(tare_g, "empty weight")
    is_first = spool_id not in current_tares(session, [spool_id])
    last_number = session.scalar(select(func.max(Tare.number)).where(Tare.spool_id == spool_id))
    tare = Tare(
        spool_id=spool_id,
        number=(last_number or 0) + 1,
        tare_g=tare_g,
        reason=reason,
        is_guess=copied_from is not None,
        copied_from_label=copied_from,
    )
    session.add(tare)
    session.flush()

    if is_first:
        for reading in _scale_readings(session, spool_id):
            if reading.tare is None:
                # A raw reading below this tare stays raw. A later correction can resolve it.
                reading.tare = tare

        session.flush()

    return tare


def preview_tare_correction(session: Session, spool_id: UUID, tare_g: Decimal) -> TareCorrection:
    """Which readings would be restated, and the balance after it. Writes nothing."""
    with leaving_nothing(session):
        lock_spool(session, spool_id)

        return restate_readings(
            session, load_book(session, spool_id), tare_g, reason=None
        ).correction


def correct_tare(
    session: Session, actor: Actor, spool_id: UUID, tare_g: Decimal, reason: str | None = None
) -> TareCorrection:
    """The empty weight was wrong: works out every weighing of the spool again.

    The old versions stay stored. The same weight again changes nothing, unless it was a guess:
    then it is confirmed, and the weighings count as measured. More than any weighing is refused.
    """
    lock_spool(session, spool_id)
    book = load_book(session, spool_id)
    saved = current_tares(session, [spool_id]).get(spool_id)
    done = restate_readings(session, book, tare_g, reason)

    if saved is not None and saved.tare_g == tare_g and not saved.is_guess:
        return done.correction

    mark_stock_changed(session, [spool_id])
    event_id = _record_correction(session, actor, book, done)

    return replace(done.correction, event_id=event_id)


@dataclass(frozen=True)
class _Corrected:
    """``tare_id`` None: nothing changed. ``readings`` are those that the owner sees restated.
    ``tares_before``, for an undo, also has the undone ones."""

    correction: TareCorrection
    readings: list[WeighIn]
    corrected_anchor: WeighIn | None
    tare_id: UUID | None = None
    tares_before: dict[str, str | None] = field(default_factory=dict)

    @property
    def ends_undo(self) -> dict[str, str]:
        spool_id = self.correction.spool_id
        ends = history.changed(history.empty_weight(spool_id))
        if self.corrected_anchor is not None:
            ends[history.anchor(spool_id)] = history.CORRECTED_SINCE
            ends[history.correction_of(self.corrected_anchor.id)] = history.CORRECTED_SINCE
        return ends


def restate_readings(
    session: Session, book: SpoolBook, tare_g: Decimal, reason: str | None
) -> _Corrected:
    """Correct an empty weight under the spool lock. The caller records the whole edit once."""
    not_negative_grams(tare_g, "empty weight")
    spool_id = book.spool.id
    saved = current_tares(session, [spool_id]).get(spool_id)
    # Undone weighings go along, so that putting one back can't bring the wrong weight back.
    all_readings = _scale_readings(session, spool_id)
    readings = [reading for reading in all_readings if reading.undone_at is None]
    restated = [_restated(reading, tare_g) for reading in readings]
    is_unchanged = saved is not None and saved.tare_g == tare_g and not saved.is_guess
    tare_id = None
    tares_before = {
        str(reading.id): None if reading.tare is None else str(reading.tare.id)
        for reading in all_readings
    }

    if not is_unchanged:
        corrected = add_tare(session, spool_id, tare_g, reason)
        tare_id = corrected.id

        for reading in all_readings:
            reading.tare = corrected

        session.flush()

    after = load_book(session, spool_id).free
    correction = TareCorrection(
        spool_id=spool_id,
        previous_tare_g=None if saved is None else saved.tare_g,
        tare_g=tare_g,
        readings=tuple(restated),
        previous_net_g=book.free.net_g,
        net_g=after.net_g,
        after=after,
    )

    anchor = book.reading if book.reading in readings else None
    return _Corrected(correction, readings, anchor, tare_id, tares_before)


def _scale_readings(session: Session, spool_id: UUID) -> list[WeighIn]:
    """Also those that don't count: undone, or for another reason."""
    return list(
        session.scalars(
            select(WeighIn)
            .where(WeighIn.spool_id == spool_id, WeighIn.gross_g.is_not(None))
            .order_by(WeighIn.place_at, WeighIn.id)
        )
    )


def _record_correction(
    session: Session,
    actor: Actor,
    book: SpoolBook,
    done: _Corrected,
) -> UUID:
    spool = book.spool
    correction, readings = done.correction, done.readings
    weighed_at = None
    corrected = None

    if len(readings) == 1:
        # The time that the history shows for that weighing.
        entry = history.entry_of_reading(session, readings[0])
        weighed_at = readings[0].measured_at if entry is None else entry.occurred_at

    anchor = history.anchor(spool.id)
    empty_weight = history.empty_weight(spool.id)
    if done.corrected_anchor is not None:
        corrected = history.entry_of_reading(session, done.corrected_anchor)

    words = history_text.empty_weight_corrected(actor, spool, correction, weighed_at)
    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="spool.tare_corrected",
            target_type="spool",
            target_id=spool.id,
            target_label=spool.label,
            sentence=words.sentence,
            detail=words.detail,
            items=words.items,
            changes={
                "tare_g": grams_change(correction.previous_tare_g, correction.tare_g),
                "net_g": grams_change(correction.previous_net_g, correction.net_g),
            },
            facts={"tare_id": str(done.tare_id), "tares_before": done.tares_before},
            corrects_event_id=corrected.id if corrected else None,
            undo=history.while_unchanged(empty_weight, anchor),
            ends_undo=done.ends_undo,
        ),
    )


def _restated(reading: WeighIn, tare_g: Decimal) -> RestatedReading:
    assert reading.gross_g is not None  # noqa: S101 - only scale readings have a tare
    if reading.why_not_counted is None:
        _refuse_above(reading, tare_g)

    return RestatedReading(
        weigh_in_id=reading.id,
        measured_at=reading.measured_at,
        gross_g=reading.gross_g,
        previous_net_g=reading.net_g,
        net_g=less_empty_spool(reading.gross_g, tare_g) if reading.gross_g >= tare_g else None,
    )


def _refuse_above(reading: WeighIn, tare_g: Decimal) -> None:
    assert reading.gross_g is not None  # noqa: S101 - only scale readings have a tare

    if reading.gross_g >= tare_g:
        return

    raise InvalidInputError(
        f"An earlier weighing of {grams_text(reading.gross_g)} would be less than this empty"
        " weight.",
        code="below_empty_weight",
        context={
            "measured_at": reading.measured_at.isoformat(),
            "gross_g": format_decimal(reading.gross_g),
        },
    )
