"""Readings: a weight on the scale, or an amount the owner states. Preview first, then save."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor, UndoRule
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.spools import history, history_text
from filamentry.spools.administration import NewReading, ReadingResult
from filamentry.spools.balance import ZERO, Balance, calculate_balance
from filamentry.spools.inputs import grams_change, grams_text, not_negative_grams, past_instant
from filamentry.spools.models import AttemptUsage, SettlementLine, Spool, Tare, WeighIn
from filamentry.spools.stock import (
    SpoolBook,
    current_tares,
    load_book,
    lock_spool,
    mark_stock_changed,
    refuse_retired,
)
from filamentry.spools.tares import add_tare
from filamentry.spools.weigh_to_confirm import suggest_usage


@dataclass(frozen=True)
class _PreparedReading:
    """A checked reading that is not stored yet. ``new_tare_g``: save this empty weight first."""

    measured_at: datetime
    gross_g: Decimal | None
    stated_net_g: Decimal | None
    tare: Tare | None
    new_tare_g: Decimal | None


def preview_reading(session: Session, spool_id: UUID, new: NewReading) -> ReadingResult:
    """What saving this reading would do. Writes nothing."""
    book = load_book(session, spool_id)
    refuse_retired(book.spool)
    prepared = _prepare(session, book.spool, new)
    tare = prepared.tare

    if prepared.new_tare_g is not None:
        tare = Tare(spool_id=spool_id, tare_g=prepared.new_tare_g)

    # Never added to the session: it only takes part in the arithmetic.
    reading = WeighIn(
        spool_id=spool_id,
        measured_at=prepared.measured_at,
        place_at=prepared.measured_at,
        gross_g=prepared.gross_g,
        stated_net_g=prepared.stated_net_g,
        tare=tare,
    )

    return _result(session, book, reading, weigh_in_id=None)


def record_reading(
    session: Session, actor: Actor, spool_id: UUID, new: NewReading
) -> ReadingResult:
    """Saves a reading. It becomes the new start of the balance unless a newer one exists."""
    spool = lock_spool(session, spool_id)
    refuse_retired(spool)
    before = load_book(session, spool_id)
    tare_before = current_tares(session, [spool_id]).get(spool_id)
    reading = save_reading(session, spool, new)
    result = _result(session, before, reading, weigh_in_id=reading.id)

    _record_event(session, actor, spool, reading, result, tare_before)

    return result


def _record_event(
    session: Session,
    actor: Actor,
    spool: Spool,
    reading: WeighIn,
    result: ReadingResult,
    tare_before: Tare | None,
) -> None:
    measured = reading.gross_g is not None

    if measured:
        words = history_text.spool_weighed(actor, spool, reading, result)
    else:
        words = history_text.amount_estimated(actor, spool, reading, result)

    changes = {"net_g": grams_change(result.previous_net_g, result.net_g)}
    anchor = history.anchor(spool.id)
    ends_undo: dict[str, str] = {}

    if result.is_latest:
        ends_undo[anchor] = history.NEWER_AMOUNT

    if reading.tare is not None and reading.tare is not tare_before:
        previous_tare_g = None if tare_before is None else tare_before.tare_g
        changes["tare_g"] = grams_change(previous_tare_g, reading.tare.tare_g)
        ends_undo |= history.changed(history.empty_weight(spool.id))

    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="spool.weighed" if measured else "spool.amount_estimated",
            target_type="spool",
            target_id=spool.id,
            target_label=spool.label,
            sentence=words.sentence,
            detail=words.detail,
            items=words.items,
            changes=changes,
            facts={"weigh_in_id": str(reading.id), "measured_at": reading.measured_at.isoformat()},
            undo=history.while_unchanged(anchor)
            if result.is_latest
            else UndoRule(possible=False, reason=history.NEWER_AMOUNT),
            ends_undo=ends_undo,
        ),
    )


def save_reading(session: Session, spool: Spool, new: NewReading) -> WeighIn:
    """Stores the reading without its activity event. Requires the lock on the spool."""
    prepared = _prepare(session, spool, new)
    tare = prepared.tare

    if prepared.new_tare_g is not None:
        tare = add_tare(session, spool.id, prepared.new_tare_g, reason=None)

    reading = WeighIn(
        spool_id=spool.id,
        measured_at=prepared.measured_at,
        place_at=prepared.measured_at,
        gross_g=prepared.gross_g,
        stated_net_g=prepared.stated_net_g,
        tare=tare,
    )
    session.add(reading)
    mark_stock_changed(session, [spool.id])

    return reading


def _prepare(session: Session, spool: Spool, new: NewReading) -> _PreparedReading:
    measured_at = past_instant(new.measured_at, utc_now())

    if (new.gross_g is None) == (new.rough_net_g is None):
        raise InvalidInputError("Give the weight on the scale or an estimate of what is left.")

    _refuse_reading_during_settled_print(session, spool, measured_at)

    if new.rough_net_g is not None:
        if new.tare_g is not None:
            raise InvalidInputError("An estimate of what is left needs no empty weight.")

        stated_net_g = not_negative_grams(new.rough_net_g, "amount left")

        return _PreparedReading(measured_at, None, stated_net_g, None, None)

    assert new.gross_g is not None  # noqa: S101 - checked above
    gross_g = not_negative_grams(new.gross_g, "weight on the scale")
    saved = current_tares(session, [spool.id]).get(spool.id)

    if new.tare_g is None and saved is None:
        raise InvalidInputError(
            "The weight of the empty spool is not known yet. Enter it, or estimate what is left.",
            code="tare_unknown",
        )

    if new.tare_g is None or (saved is not None and saved.tare_g == new.tare_g):
        assert saved is not None  # noqa: S101 - the case without one was refused above
        tare, new_tare_g, tare_g = saved, None, saved.tare_g
    else:
        tare_g = not_negative_grams(new.tare_g, "empty weight")
        tare, new_tare_g = None, tare_g

    if gross_g < tare_g:
        raise InvalidInputError(
            f"That is less than the empty spool, {grams_text(tare_g)}. Check the scale or change"
            " the empty weight.",
            code="below_empty_weight",
        )

    return _PreparedReading(measured_at, gross_g, None, tare, new_tare_g)


def _refuse_reading_during_settled_print(
    session: Session, spool: Spool, measured_at: datetime
) -> None:
    """A late entry of a reading taken during a print that is already settled.

    Nobody can tell which part of the confirmed usage the scale had already seen.
    """
    overlapping = session.scalar(
        select(SettlementLine.id)
        .join(AttemptUsage, AttemptUsage.attempt_id == SettlementLine.attempt_id)
        .where(
            SettlementLine.spool_id == spool.id,
            SettlementLine.superseded_by_id.is_(None),
            SettlementLine.grams > 0,
            AttemptUsage.simulated.is_(False),
            AttemptUsage.effective_at > measured_at,
            or_(AttemptUsage.started_at.is_(None), AttemptUsage.started_at < measured_at),
        )
        .limit(1)
    )

    if overlapping is not None:
        raise ConflictError(
            "This weighing was taken during a print whose usage is already confirmed, so it is"
            " unclear what the scale had seen. Weigh the spool again now.",
            code="weigh_in_during_settled_print",
        )


def _result(
    session: Session, before: SpoolBook, reading: WeighIn, weigh_in_id: UUID | None
) -> ReadingResult:
    is_latest = before.reading is None or reading.measured_at >= before.reading.measured_at
    after: Balance = before.balance
    delta_g: Decimal | None = ZERO
    suggestion = None

    if is_latest:
        after = calculate_balance(reading, before.entries, before.holds)
        suggestion = suggest_usage(session, before, reading, after)

    assert after.net_g is not None  # noqa: S101 - there is a reading, so the amount is known

    if before.balance.net_g is None:
        delta_g = None
    elif is_latest:
        delta_g = after.net_g - before.balance.net_g

    return ReadingResult(
        spool_id=before.spool.id,
        weigh_in_id=weigh_in_id,
        is_latest=is_latest,
        reading_net_g=reading.net_g,
        previous_net_g=before.balance.net_g,
        delta_g=delta_g,
        net_g=after.net_g,
        reserved_g=after.reserved_g,
        available_g=after.available_g or ZERO,
        over_reserved_g=after.over_reserved_g or ZERO,
        suggestion=suggestion,
    )
