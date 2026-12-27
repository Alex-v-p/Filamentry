"""Readings: a weight on the scale, or an amount the owner states."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor, LinkedItem, UndoRule
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.spools import history, history_text
from filamentry.spools.administration import (
    EntryKind,
    NewReading,
    ReadingResult,
    WeighedWhen,
)
from filamentry.spools.books import SpoolBook, load_book
from filamentry.spools.history_contracts import NotCountedReason
from filamentry.spools.inputs import grams_change, grams_text, not_negative_grams, past_instant
from filamentry.spools.measuring import suggest_usage
from filamentry.spools.models import AttemptUsage, SettlementLine, Spool, Tare, WeighIn
from filamentry.spools.print_rows import stretch_of
from filamentry.spools.stock import (
    current_tares,
    lock_spool,
    mark_stock_changed,
    refuse_retired,
)
from filamentry.spools.tares import add_tare

ZERO = Decimal(0)

# D4, "Correct the amount".
_LONGEST_NOTE = 200


def record_reading(
    session: Session, actor: Actor, spool_id: UUID, new: NewReading
) -> ReadingResult:
    """Saves a reading. It becomes the new start of the balance, unless a newer one exists or it
    doesn't count (``ReadingResult.not_counted``)."""
    spool = lock_spool(session, spool_id)
    refuse_retired(spool)
    before = load_book(session, spool_id)
    tare_before = current_tares(session, [spool_id]).get(spool_id)
    reading = save_reading(session, spool, new)
    result = _result(session, before, reading)

    _record_event(session, actor, before, new, reading, result, tare_before)

    return result


def _record_event(
    session: Session,
    actor: Actor,
    before: SpoolBook,
    new: NewReading,
    reading: WeighIn,
    result: ReadingResult,
    tare_before: Tare | None,
) -> None:
    spool = before.spool
    during = _print_of(session, reading)
    changes = {"net_g": grams_change(result.previous_net_g, result.net_g)}
    facts: dict[str, Any] = {
        "weigh_in_id": str(reading.id),
        "measured_at": reading.measured_at.isoformat(),
    }
    ends_undo: dict[str, str] = {}
    corrected = None

    if reading.corrects_amount:
        action = "ledger.adjusted"
        words = history_text.amount_corrected(actor, spool, reading, result)
        facts["kind"] = EntryKind.CORRECTION.value
    elif reading.gross_g is None:
        action = "spool.amount_estimated"
        words = history_text.amount_estimated(actor, spool, reading, result, during)
    else:
        action = "spool.weighed"
        words = history_text.spool_weighed(actor, spool, reading, result, during)

    if result.is_latest:
        anchor = history.anchor(spool.id)
        ends_undo[anchor] = (
            history.CORRECTED_SINCE if reading.corrects_amount else history.NEWER_AMOUNT
        )

    if reading.corrects_amount and result.is_latest and before.reading is not None:
        corrected = history.entry_of_reading(session, before.reading)
        ends_undo[history.correction_of(before.reading.id)] = history.CORRECTED_SINCE

    if reading.tare is not None and (tare_before is None or reading.tare.id != tare_before.id):
        previous_tare_g = None if tare_before is None else tare_before.tare_g
        changes["tare_g"] = grams_change(previous_tare_g, reading.tare.tare_g)
        facts["tare_id"] = str(reading.tare.id)
        facts["weighings_that_waited"] = _others_with(session, reading)
        ends_undo |= history.changed(history.empty_weight(spool.id))

    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="spool",
            target_id=spool.id,
            target_label=spool.label,
            sentence=words.sentence,
            detail=words.detail,
            items=(*words.items, *(() if during is None else (during,))),
            changes=changes,
            facts=facts,
            corrects_event_id=corrected.id if corrected else None,
            undo=_undo_rule(spool, reading.id, result, saved_with_print=new.saved_with_print),
            ends_undo=ends_undo,
        ),
    )


def _others_with(session: Session, reading: WeighIn) -> list[str]:
    """Earlier weighings that got their empty weight from this one."""
    others = select(WeighIn.id).where(WeighIn.tare_id == reading.tare_id, WeighIn.id != reading.id)

    return [str(reading_id) for reading_id in session.scalars(others)]


def _undo_rule(
    spool: Spool, reading_id: UUID, result: ReadingResult, *, saved_with_print: bool
) -> UndoRule:
    # A weighing that was saved with a print ("Yes") can still be undone after a newer weighing: the
    # history is worked out again and the newest one counts (D4). Only a correction of this weighing
    # stands in the way: that has to be undone first (D9, "Corrected later"), and it can't be any
    # more once a newer weighing counts.
    if saved_with_print:
        return history.while_unchanged(history.exists(spool.id), history.correction_of(reading_id))

    if result.is_latest:
        return history.while_unchanged(history.anchor(spool.id))
    if result.not_counted is None:
        return UndoRule(possible=False, reason=history.NEWER_AMOUNT)

    # It changed nothing, so nothing newer can stand in the way; entering the empty weight can.
    return history.while_unchanged(history.empty_weight(spool.id))


def _print_of(session: Session, reading: WeighIn) -> LinkedItem | None:
    """The print that was using the spool, as the owner answered."""
    if reading.during_attempt_id is None:
        return None

    attempt = session.get_one(AttemptUsage, reading.during_attempt_id)

    return LinkedItem("attempt", attempt.attempt_id, attempt.label)


def save_reading(
    session: Session, spool: Spool, new: NewReading, tare_copied_from: str | None = None
) -> WeighIn:
    """Stores the reading without its activity event. Requires the lock on the spool.

    ``tare_copied_from``: the empty weight given with it is a guess, copied from this spool.
    """
    measured_at = past_instant(new.measured_at, utc_now())

    if (new.gross_g is None) == (new.rough_net_g is None):
        raise InvalidInputError("Give the weight on the scale or an estimate of what is left.")

    if new.corrects_amount and new.rough_net_g is None:
        raise InvalidInputError(
            "Type the grams that are really on the spool to correct its number.",
            code="grams_needed",
        )

    reading = WeighIn(
        spool_id=spool.id,
        measured_at=measured_at,
        place_at=_place_in_history(session, spool, new, measured_at),
        corrects_amount=new.corrects_amount,
        note=checked_note(new.note),
        during_attempt_id=new.during_attempt_id,
        relation=new.when,
        not_counted=(NotCountedReason.ORDER_UNKNOWN if new.when is WeighedWhen.NOT_SURE else None),
    )

    if reading.not_counted is None:
        _refuse_reading_during_settled_print(session, spool, reading)

    if new.rough_net_g is not None:
        if new.tare_g is not None:
            raise InvalidInputError("An estimate of what is left needs no empty weight.")

        reading.stated_net_g = not_negative_grams(new.rough_net_g, "amount left")
    else:
        assert new.gross_g is not None  # noqa: S101 - checked above
        reading.gross_g = not_negative_grams(new.gross_g, "weight on the scale")
        reading.tare = _tare_for(session, spool, new, tare_copied_from)

        if reading.net_g is not None and reading.net_g < 0:
            assert reading.tare is not None  # noqa: S101 - without it there is no net weight
            raise InvalidInputError(
                f"That is less than the empty spool, {grams_text(reading.tare.tare_g)}. Check the"
                " scale or change the empty weight.",
                code="below_empty_weight",
            )

    session.add(reading)
    mark_stock_changed(session, [spool.id])

    return reading


def checked_note(note: str | None) -> str | None:
    text = (note or "").strip()

    if len(text) > _LONGEST_NOTE:
        raise InvalidInputError(f"A note has at most {_LONGEST_NOTE} characters.")

    return text or None


def _tare_for(
    session: Session, spool: Spool, new: NewReading, copied_from: str | None
) -> Tare | None:
    """The empty weight that this reading goes by. None: nobody knows it yet."""
    saved = current_tares(session, [spool.id]).get(spool.id)

    if new.tare_g is None or (saved is not None and saved.tare_g == new.tare_g):
        return saved

    return add_tare(session, spool.id, new.tare_g, reason=None, copied_from=copied_from)


def _place_in_history(
    session: Session, spool: Spool, new: NewReading, measured_at: datetime
) -> datetime:
    """Decides which use the reading already contains, whatever the time that is shown."""
    if new.place_at is not None and not spool.simulated:
        raise InvalidInputError("Only a sample spool goes by the clock of the recording.")

    place_at = new.place_at or measured_at

    if new.when is None:
        return place_at

    if new.during_attempt_id is None:
        raise InvalidInputError("Say which print was using the spool.")

    attempt = session.get(AttemptUsage, new.during_attempt_id, populate_existing=True)

    if attempt is None:
        raise ConflictError("Nothing is known about this print.", code="print_unknown")

    stretch = stretch_of(attempt)
    # The print can have ended, or have been confirmed, before this was saved. The scale was read
    # before that, so the reading never stands after the end.
    comes_before = {
        WeighedWhen.BEFORE: stretch.began_at or stretch.ended_by,
        WeighedWhen.AFTER_START: stretch.ended_by,
    }.get(new.when)

    if comes_before is None:
        return place_at

    # The smallest step the database keeps: nothing else can stand in between.
    return min(place_at, comes_before - timedelta(microseconds=1))


def _refuse_reading_during_settled_print(session: Session, spool: Spool, reading: WeighIn) -> None:
    """A late entry of a reading taken during a print that is already settled.

    Nobody can tell which part of the confirmed usage the scale had already seen. Not for the print
    that the owner gave an answer about: "What confirming a print frees" then says what is left.
    """
    measured_at = reading.place_at
    overlapping = session.scalar(
        select(SettlementLine.id)
        .join(AttemptUsage, AttemptUsage.attempt_id == SettlementLine.attempt_id)
        .where(
            SettlementLine.spool_id == spool.id,
            SettlementLine.attempt_id.is_distinct_from(reading.during_attempt_id),
            SettlementLine.superseded_by_id.is_(None),
            SettlementLine.grams > 0,
            AttemptUsage.is_voided.is_(False),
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


def _result(session: Session, before: SpoolBook, reading: WeighIn) -> ReadingResult:
    after = load_book(session, before.spool.id)
    is_latest = after.reading is not None and after.reading.id == reading.id
    net_before, net_after = before.free.net_g, after.free.net_g
    suggestion = None

    if is_latest and reading.gross_g is not None:
        suggestion = suggest_usage(session, reading)

    return ReadingResult(
        spool_id=before.spool.id,
        weigh_in_id=reading.id,
        is_latest=is_latest,
        reading_net_g=reading.net_g,
        previous_net_g=net_before,
        delta_g=None if net_before is None or net_after is None else net_after - net_before,
        net_g=net_after,
        reserved_g=after.free.reserved_g,
        available_g=after.free.new_plates_g,
        over_reserved_g=after.free.short_g or ZERO,
        suggestion=suggestion,
        not_counted=reading.why_not_counted,
    )
