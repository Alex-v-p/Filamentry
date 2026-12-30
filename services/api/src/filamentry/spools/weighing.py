"""Readings: a weight on the scale, or an amount the owner states."""

from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor, LinkedItem, UndoRule
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, Issue, NotFoundError
from filamentry.core.quick_contracts import QuickWrite, warning_issue
from filamentry.spools import history, history_text
from filamentry.spools.administration import (
    EntryKind,
    NewReading,
    ReadingResult,
    WeighedWhen,
)
from filamentry.spools.books import SpoolBook, load_book
from filamentry.spools.free_filament_types import AmountCertainty
from filamentry.spools.history_contracts import NotCountedReason
from filamentry.spools.history_format import spool_item
from filamentry.spools.inputs import grams_change, grams_text, not_negative_grams, past_instant
from filamentry.spools.measuring import suggest_usage
from filamentry.spools.models import AttemptUsage, SettlementLine, Spool, Tare, WeighIn
from filamentry.spools.print_rows import stretch_of
from filamentry.spools.stock import (
    current_tares,
    lock_spool,
    mark_stock_changed,
    refuse_other_kind,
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
    with session.begin_nested():
        reading, result = save_with_warning(session, before, new)
        event_id = _record_event(session, actor, before, new, reading, result, tare_before)

    return replace(result, event_id=event_id)


def save_with_warning(
    session: Session, before: SpoolBook, new: NewReading
) -> tuple[WeighIn, ReadingResult]:
    """Used by both a standalone weighing and an edit of a spool with its amount."""
    revision = before.spool.stock_revision
    reading = save_reading(session, before.spool, new)
    result = _result(session, before, reading)
    if new.retain_uncounted and not new.gain_checked_by_form:
        _check_heavier(before, result, new, revision)

    return reading, result


def _check_heavier(
    before: SpoolBook, result: ReadingResult, new: NewReading, revision: int
) -> None:
    """Allow five grams of scale drift, as on the detailed weighing form."""
    if (
        new.gross_g is None
        or new.when in (WeighedWhen.BEFORE, WeighedWhen.AFTER_START)
        or not result.is_latest
        or result.delta_g is None
        or result.delta_g <= 5
        or before.free.certainty
        not in (AmountCertainty.MEASURED, AmountCertainty.ESTIMATED, AmountCertainty.OLD_READING)
    ):
        return

    issue = Issue(
        code="heavier",
        kind="warning",
        field="gross_g",
        message=f"This weighs {grams_text(result.delta_g)} more than expected.",
    )
    evidence = (
        revision,
        new.gross_g,
        new.tare_g,
        new.when,
        new.during_attempt_id,
        new.measured_at,
        new.place_at,
        result.previous_net_g,
        result.net_g,
    )
    warning = warning_issue(
        issue,
        request=QuickWrite(override_tokens=list(new.override_tokens)),
        scope=f"weigh:{before.spool.id}",
        current_basis=str(evidence),
    )
    if warning:
        raise ConflictError(issue.message, code=issue.code, issues=[warning])


def reading_facts(session: Session, reading: WeighIn, tare_before: Tare | None) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "weigh_in_id": str(reading.id),
        "measured_at": reading.measured_at.isoformat(),
    }
    if reading.tare is not None and (tare_before is None or reading.tare.id != tare_before.id):
        facts["tare_id"] = str(reading.tare.id)
        facts["weighings_that_waited"] = _others_with(session, reading)

    return facts


def _record_event(
    session: Session,
    actor: Actor,
    before: SpoolBook,
    new: NewReading,
    reading: WeighIn,
    result: ReadingResult,
    tare_before: Tare | None,
) -> UUID:
    spool = before.spool
    during = _print_of(session, reading)
    changes = {"net_g": grams_change(result.previous_net_g, result.net_g)}
    facts = reading_facts(session, reading, tare_before)
    if new.retain_uncounted:
        facts["weight_only"] = True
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
        # "The number was wrong" is a newer amount too (D9, "The spool has a newer weighing").
        ends_undo[history.anchor(spool.id)] = history.NEWER_AMOUNT

    if reading.corrects_amount and result.is_latest and before.reading is not None:
        corrected = history.entry_of_reading(session, before.reading)
        ends_undo[history.correction_of(before.reading.id)] = history.CORRECTED_SINCE

    if reading.tare is not None and (tare_before is None or reading.tare.id != tare_before.id):
        previous_tare_g = None if tare_before is None else tare_before.tare_g
        changes["tare_g"] = grams_change(previous_tare_g, reading.tare.tare_g)
        ends_undo |= history.changed(history.empty_weight(spool.id))

    return activity.record(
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
            undo=_undo_rule(
                spool, reading.id, result, independent=new.saved_with_print or new.retain_uncounted
            ),
            ends_undo=ends_undo,
        ),
    )


def _others_with(session: Session, reading: WeighIn) -> list[str]:
    """Earlier weighings that got their empty weight from this one."""
    others = select(WeighIn.id).where(WeighIn.tare_id == reading.tare_id, WeighIn.id != reading.id)

    return [str(reading_id) for reading_id in session.scalars(others)]


def _undo_rule(
    spool: Spool, reading_id: UUID, result: ReadingResult, *, independent: bool
) -> UndoRule:
    # A weighing that was saved with a print ("Yes") can still be undone after a newer weighing: the
    # history is worked out again and the newest one counts (D4). Only a correction of this weighing
    # stands in the way: that has to be undone first (D9, "Corrected later"), and it can't be any
    # more once a newer weighing counts.
    if independent:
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
        message = (
            "Enter the weight on the scale."
            if new.gross_g is None
            else "Give the weight on the scale or an estimate of what is left."
        )
        raise InvalidInputError(
            message, issues=[Issue(code="weight", field="gross_g", message=message)]
        )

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
        relation=new.when if new.during_attempt_id is not None else None,
        not_counted=(NotCountedReason.ORDER_UNKNOWN if new.when is WeighedWhen.NOT_SURE else None),
    )

    if (
        new.retain_uncounted
        and new.when is None
        and new.gross_g is not None
        and (
            new.during_attempt_id is not None
            or any(
                one.ended_by is None and (one.began_at is None or one.began_at <= reading.place_at)
                for one in load_book(session, spool.id).facts.prints
            )
        )
    ):
        reading.not_counted = NotCountedReason.ORDER_UNKNOWN

    if reading.not_counted is None:
        try:
            _refuse_reading_during_settled_print(session, spool, reading)
        except ConflictError:
            if not new.retain_uncounted:
                raise
            reading.not_counted = NotCountedReason.ORDER_UNKNOWN

    if new.rough_net_g is not None:
        if new.tare_g is not None:
            raise InvalidInputError("An estimate of what is left needs no empty weight.")

        reading.stated_net_g = not_negative_grams(new.rough_net_g, "amount left")
    else:
        assert new.gross_g is not None  # noqa: S101 - checked above
        reading.gross_g = not_negative_grams(new.gross_g, "weight on the scale")
        reading.tare = _tare_for(session, spool, new, tare_copied_from)

        if reading.below_tare and not new.retain_uncounted:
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

    if new.during_attempt_id is None:
        if new.when is None or (new.retain_uncounted and new.when is WeighedWhen.NOT_SURE):
            return place_at
        raise InvalidInputError("Say which print was using the spool.")

    attempt = session.get(AttemptUsage, new.during_attempt_id, populate_existing=True)

    if attempt is None:
        raise ConflictError("Nothing is known about this print.", code="print_unknown")

    refuse_other_kind(spool, simulated=attempt.simulated)
    if new.when is None:
        return place_at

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


def place_reading(
    session: Session,
    actor: Actor,
    weigh_in_id: UUID,
    when: WeighedWhen,
    *,
    attempt_id: UUID | None = None,
    override_tokens: tuple[str, ...] = (),
) -> ReadingResult:
    """Resolve uncertain timing at the original scale time, without changing any print."""
    reading = session.get(WeighIn, weigh_in_id)
    if reading is None:
        raise NotFoundError("This weighing does not exist.", code="weigh_in_not_found")

    spool = lock_spool(session, reading.spool_id)
    session.refresh(reading)
    if reading.why_not_counted is not NotCountedReason.ORDER_UNKNOWN:
        raise ConflictError(
            "This reading has changed. Check its timing again.", code="question_changed"
        )
    if when is WeighedWhen.NOT_SURE:
        raise InvalidInputError("Choose when the weighing was taken.", code="timing_unknown")

    before = load_book(session, spool.id)
    revision = spool.stock_revision
    print_id = attempt_id or reading.during_attempt_id
    if reading.during_attempt_id and print_id != reading.during_attempt_id:
        raise ConflictError("This weighing belongs to another print.", code="question_changed")
    new = NewReading(
        gross_g=reading.gross_g,
        measured_at=reading.measured_at,
        when=when,
        during_attempt_id=print_id,
        place_at=reading.place_at if spool.simulated else None,
        override_tokens=override_tokens,
    )
    old = _timing(reading)
    with session.begin_nested():
        reading.place_at = _place_in_history(session, spool, new, reading.measured_at)
        reading.relation = when
        reading.during_attempt_id = print_id
        reading.not_counted = None
        _refuse_reading_during_settled_print(session, spool, reading)
        mark_stock_changed(session, [spool.id])
        result = _result(session, before, reading)
        _check_heavier(before, result, new, revision)
        item = spool_item(spool)
        corrected = history.correction_of(weigh_in_id)
        ends = history.changed(corrected)
        if result.is_latest:
            ends[history.anchor(spool.id)] = history.NEWER_AMOUNT
        event_id = activity.record(
            session,
            ActivityEvent(
                actor=actor,
                action="spool.weighed",
                target_type="spool",
                target_id=spool.id,
                target_label=spool.label,
                sentence=t"Placed the weighing of {item} in time",
                items=(item,),
                changes={"net_g": grams_change(result.previous_net_g, result.net_g)},
                facts={
                    "weigh_in_id": str(reading.id),
                    "placed_reading_id": str(reading.id),
                    "timing_before": old,
                    "timing_after": _timing(reading),
                },
                undo=history.while_unchanged(history.exists(spool.id), corrected),
                ends_undo=ends,
            ),
        )

    return replace(result, event_id=event_id)


def _timing(reading: WeighIn) -> dict[str, str | None]:
    return {
        "place_at": reading.place_at.isoformat(),
        "attempt_id": str(reading.during_attempt_id) if reading.during_attempt_id else None,
        "relation": reading.relation,
        "not_counted": reading.not_counted,
    }
