"""Readings, empty-spool weights and what a reading says about unconfirmed prints."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.quantities import format_decimal
from filamentry.spools.administration import (
    NewReading,
    ReadingResult,
    RestatedReading,
    TareCorrection,
    UnconfirmedPrint,
    UsageSuggestion,
)
from filamentry.spools.balance import ZERO, Balance, calculate_balance, is_contained
from filamentry.spools.contracts import AmountState, ReservationState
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

# --- Readings -----------------------------------------------------------------------------------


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
    reading = save_reading(session, spool, new)
    result = _result(session, before, reading, weigh_in_id=reading.id)

    measured = reading.gross_g is not None
    how = "Weighed" if measured else "Estimated"
    difference = ""

    if not result.is_latest:
        difference = " A newer reading exists, so the balance stays the same."
    elif result.delta_g is not None and result.delta_g != 0:
        direction = "more" if result.delta_g > 0 else "less"
        difference = f" That is {grams_text(abs(result.delta_g))} {direction} than expected."

    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="spool.weighed" if measured else "spool.amount_estimated",
            target_type="spool",
            target_id=spool.id,
            target_label=spool.label,
            summary=f"{how} {spool.label}: {grams_text(result.reading_net_g)} left.{difference}",
            changes={"net_g": grams_change(result.previous_net_g, result.net_g)},
        ),
    )

    return result


def save_reading(session: Session, spool: Spool, new: NewReading) -> WeighIn:
    """Stores the reading without its activity event. Requires the lock on the spool."""
    prepared = _prepare(session, spool, new)
    tare = prepared.tare

    if prepared.new_tare_g is not None:
        tare = add_tare(session, spool.id, prepared.new_tare_g, reason=None)

    reading = WeighIn(
        spool_id=spool.id,
        measured_at=prepared.measured_at,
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
        suggestion = _suggest_usage(session, before, reading, after)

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


# --- Weigh to confirm ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _UnconfirmedUse:
    """One channel of a print that ended, or may have ended, without a confirmed amount."""

    print_key: UUID  # the planned run, or the attempt when it was not planned
    planned_run_id: UUID | None
    attempt_id: UUID | None
    channel: int | None
    label: str | None
    started_at: datetime | None
    ended_by: datetime | None


def _suggest_usage(
    session: Session, before: SpoolBook, reading: WeighIn, after: Balance
) -> UsageSuggestion | None:
    """The measured difference, when it can only come from prints that wait for confirmation.

    Both ends must be weighed, and every waiting print must lie entirely between the two readings:
    otherwise the difference is not the usage of a print, and nothing is suggested.
    """
    previous = before.reading
    both_weighed = (
        previous is not None
        and previous.amount_state is AmountState.MEASURED
        and reading.amount_state is AmountState.MEASURED
    )

    if previous is None or not both_weighed:
        return None

    used_g = (before.balance.net_g or ZERO) - (after.net_g or ZERO)
    waiting = [
        use
        for use in _unconfirmed_uses(session, before)
        if use.ended_by is None or not is_contained(use.ended_by, previous)
    ]
    all_in_between = all(
        use.started_at is not None
        and use.started_at >= previous.measured_at
        and use.ended_by is not None
        and is_contained(use.ended_by, reading)
        for use in waiting
    )

    if not waiting or not all_in_between or used_g <= 0:
        return None

    return UsageSuggestion(
        used_g=used_g,
        prints=_group_by_print(waiting),
        includes_estimates=before.balance.estimated_since_g != 0,
    )


def _unconfirmed_uses(session: Session, book: SpoolBook) -> list[_UnconfirmedUse]:
    """From the reservations that wait for usage, and from settled lines without grams."""
    waiting_holds = [
        hold for hold in book.holds if hold.state == ReservationState.AWAITING_SETTLEMENT
    ]
    run_ids = {hold.planned_run_id for hold in waiting_holds}
    attempt_of_run = {
        attempt.planned_run_id: attempt.attempt_id
        for attempt in session.scalars(
            select(AttemptUsage).where(AttemptUsage.planned_run_id.in_(run_ids))
        )
    }
    uses = [
        _UnconfirmedUse(
            print_key=hold.planned_run_id,
            planned_run_id=hold.planned_run_id,
            attempt_id=attempt_of_run.get(hold.planned_run_id),
            channel=hold.channel,
            label=hold.label,
            started_at=hold.started_at,
            ended_by=hold.ended_by,
        )
        for hold in waiting_holds
    ]

    lines_without_grams = session.execute(
        select(SettlementLine, AttemptUsage)
        .join(AttemptUsage, AttemptUsage.attempt_id == SettlementLine.attempt_id)
        .where(
            SettlementLine.spool_id == book.spool.id,
            SettlementLine.superseded_by_id.is_(None),
            SettlementLine.grams.is_(None),
            AttemptUsage.simulated.is_(False),
        )
        .order_by(SettlementLine.id)
    )

    for line, attempt in lines_without_grams:
        # Its reservation is in the list already.
        if attempt.planned_run_id in run_ids:
            continue

        uses.append(
            _UnconfirmedUse(
                print_key=attempt.attempt_id,
                planned_run_id=attempt.planned_run_id,
                attempt_id=attempt.attempt_id,
                channel=line.channel,
                label=None,
                started_at=attempt.started_at,
                ended_by=attempt.effective_at,
            )
        )

    return uses


def _group_by_print(uses: Sequence[_UnconfirmedUse]) -> tuple[UnconfirmedPrint, ...]:
    by_print: dict[UUID, list[_UnconfirmedUse]] = {}

    for use in uses:
        by_print.setdefault(use.print_key, []).append(use)

    return tuple(
        UnconfirmedPrint(
            planned_run_id=group[0].planned_run_id,
            attempt_id=group[0].attempt_id,
            channel=group[0].channel if len(group) == 1 else None,
            label=group[0].label,
        )
        for group in by_print.values()
    )


# --- Empty-spool weight -------------------------------------------------------------------------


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
