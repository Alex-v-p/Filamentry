"""Confirmed usage per attempt: settling, correcting and linking to a planned run.

An attempt's usage is counted once. Repeated requests change nothing, and a correction replaces
single lines with compensating entries at the time the print ended.
"""

from collections.abc import Iterable, Sequence
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.idempotency import run_once
from filamentry.core.quantities import format_decimal
from filamentry.core.signals import Provenance
from filamentry.spools import reservations
from filamentry.spools.administration import EntryKind
from filamentry.spools.balance import is_contained
from filamentry.spools.contracts import (
    AttemptTimes,
    LineEffect,
    SettledLine,
    Settlement,
    SettlementResult,
    UsageLine,
)
from filamentry.spools.inputs import grams_text, not_negative_grams
from filamentry.spools.models import (
    AttemptUsage,
    LedgerEntry,
    SettlementLine,
    SettlementRow,
    Spool,
    WeighIn,
)
from filamentry.spools.placement import place_usage
from filamentry.spools.stock import (
    latest_readings,
    load_books,
    lock_spools,
    mark_stock_changed,
)


class _Receipt(BaseModel):
    """What is stored per request key."""

    number: int


# --- Settling -----------------------------------------------------------------------------------


def settle_attempt(session: Session, actor: Actor, settlement: Settlement) -> SettlementResult:
    """Records the usage, updates balances and closes the run's reservation, in one step.

    The result describes the settlement that counts now, also when this was a repeat.

    Raises ConflictError with code ``already_settled`` (different lines without ``corrects``) or
    ``weigh_in_during_print`` (the order of a weigh-in and the usage is unclear: ask the owner).
    """
    _check_lines(settlement.lines)
    changed = False

    def settle_once() -> _Receipt:
        nonlocal changed
        changed = _settle(session, actor, settlement)

        return _Receipt(number=_lock_attempt(session, settlement.attempt_id).settlement_number)

    with session.begin_nested():
        run_once(
            session,
            scope=f"spools.settle:{settlement.attempt_id}",
            key=settlement.request_key,
            request=_fingerprint(settlement),
            result_type=_Receipt,
            operation=settle_once,
        )

    return _describe(session, settlement.attempt_id, changed)


def _check_lines(lines: Sequence[UsageLine]) -> None:
    if not lines:
        raise InvalidInputError("Say what the print used. Nothing at all is 0 g.")

    if len({(line.spool_id, line.channel) for line in lines}) != len(lines):
        raise InvalidInputError(
            "The same spool and channel is listed twice. Add the amounts together.",
            code="duplicate_line",
        )

    for line in lines:
        if line.grams is not None:
            not_negative_grams(line.grams, "used amount")
        if line.after_weigh_in_g is None:
            continue

        not_negative_grams(line.after_weigh_in_g, "amount used after the weighing")

        if line.grams is None or line.after_weigh_in_g > line.grams:
            raise InvalidInputError(
                "The amount used after the weighing cannot be more than the whole usage."
            )


def _fingerprint(settlement: Settlement) -> dict[str, object]:
    """The part of a request that must be equal when its key is used again."""
    lines = sorted(
        [
            str(line.spool_id),
            str(line.channel),
            None if line.grams is None else format_decimal(line.grams),
            line.provenance.value,
            None if line.after_weigh_in_g is None else format_decimal(line.after_weigh_in_g),
        ]
        for line in settlement.lines
    )

    return {"lines": lines, "corrects": settlement.corrects, "simulated": settlement.simulated}


def _settle(session: Session, actor: Actor, settlement: Settlement) -> bool:
    """Returns False when the attempt already has exactly this usage."""
    attempt = _lock_attempt(session, settlement.attempt_id)
    linked_now = _link(session, attempt, settlement.planned_run_id)
    current = _active_lines(session, attempt.attempt_id)
    kept = _unchanged_lines(current, settlement.lines)
    is_first = attempt.settlement_number == 0

    if not is_first and len(kept) == len(current) == len(settlement.lines):
        # The same usage, but the owner now also said which planned run it was.
        if linked_now:
            _close_run(session, attempt, record_event=True)

        return False

    _check_correction(attempt, settlement)

    if is_first:
        attempt.simulated = settlement.simulated
        attempt.started_at = settlement.times.started_at
        attempt.ended_after = settlement.times.ended_after
        # Without a known end, the print is certainly over by now.
        attempt.effective_at = settlement.times.ended_by or utc_now()

    replaced = [line for line in current if line.id not in kept]
    kept_keys = {(line.spool_id, line.channel) for line in current if line.id in kept}
    added = [line for line in settlement.lines if (line.spool_id, line.channel) not in kept_keys]

    touched = {line.spool_id for line in [*replaced, *added] if line.spool_id is not None}
    run_id = attempt.planned_run_id
    run_spools = set() if run_id is None else reservations.spools_of_run(session, run_id)
    spools = lock_spools(session, touched | run_spools)

    attempt.settlement_number += 1
    numbered = SettlementRow(attempt_id=attempt.attempt_id, number=attempt.settlement_number)
    session.add(numbered)
    session.flush()

    _replace_lines(session, replaced, numbered)
    _add_lines(session, attempt, numbered, added, spools)

    if not attempt.simulated:
        mark_stock_changed(session, touched)
        _close_run(session, attempt, record_event=False)

    _record_settlement(session, actor, attempt, spools)

    return True


def _check_correction(attempt: AttemptUsage, settlement: Settlement) -> None:
    current_number = attempt.settlement_number
    context = {"current_number": current_number}

    if current_number == 0:
        if settlement.corrects is not None:
            raise ConflictError(
                "There is no confirmed usage to correct yet.", code="nothing_to_correct"
            )
        return

    if settlement.corrects is None:
        raise ConflictError(
            "The usage of this print is already confirmed. Correct it instead.",
            code="already_settled",
            context=context,
        )

    if settlement.corrects != current_number:
        raise ConflictError(
            "This usage was corrected in the meantime. Reload and try again.",
            code="settlement_outdated",
            context=context,
        )

    if settlement.simulated != attempt.simulated:
        raise ConflictError(
            "A simulated print cannot become a real one, or the other way around.",
            code="simulation_mismatch",
        )


def _unchanged_lines(current: Sequence[SettlementLine], wanted: Sequence[UsageLine]) -> set[UUID]:
    return {line.id for line in current if _as_usage(line) in wanted}


def _as_usage(line: SettlementLine) -> UsageLine:
    return UsageLine(
        spool_id=line.spool_id,
        channel=line.channel,
        grams=line.grams,
        provenance=Provenance(line.provenance),
        after_weigh_in_g=line.after_weigh_in_g,
    )


def _replace_lines(
    session: Session, replaced: Sequence[SettlementLine], correction: SettlementRow
) -> None:
    """Takes lines out with compensating entries. Nothing that was recorded is changed or lost."""
    for line in replaced:
        line.superseded_by_id = correction.id

        for entry in _entries_of(session, [line.id]):
            session.add(
                LedgerEntry(
                    spool_id=entry.spool_id,
                    kind=EntryKind.USAGE,
                    grams=-entry.grams,
                    occurred_at=entry.occurred_at,
                    provenance=entry.provenance,
                    settlement_line_id=line.id,
                    reverses_id=entry.id,
                )
            )

    # The old lines must be out of the unique index before the new ones go in.
    session.flush()


def _add_lines(
    session: Session,
    attempt: AttemptUsage,
    numbered: SettlementRow,
    added: Sequence[UsageLine],
    spools: dict[UUID, Spool],
) -> None:
    readings = latest_readings(session, spools)

    for usage in added:
        line = SettlementLine(
            attempt_id=attempt.attempt_id,
            settlement_id=numbered.id,
            spool_id=usage.spool_id,
            channel=usage.channel,
            grams=usage.grams,
            provenance=usage.provenance,
            after_weigh_in_g=usage.after_weigh_in_g,
        )
        session.add(line)
        session.flush()

        if usage.spool_id is not None and not attempt.simulated:
            assert attempt.effective_at is not None  # noqa: S101 - set at the first settlement
            placed = place_usage(
                usage,
                started_at=attempt.started_at,
                effective_at=attempt.effective_at,
                weighed_at=_measured_at(readings.get(usage.spool_id)),
                spool_label=spools[usage.spool_id].label,
            )
            session.add_all(
                LedgerEntry(
                    spool_id=usage.spool_id,
                    kind=EntryKind.USAGE,
                    grams=-part.grams,
                    occurred_at=part.occurred_at,
                    provenance=usage.provenance,
                    settlement_line_id=line.id,
                )
                for part in placed
            )
            session.flush()


def _measured_at(reading: WeighIn | None) -> datetime | None:
    return None if reading is None else reading.measured_at


def _close_run(session: Session, attempt: AttemptUsage, *, record_event: bool) -> None:
    """Brings the reservations of the linked run in line with the confirmed usage."""
    if attempt.planned_run_id is None or attempt.settlement_number == 0 or attempt.simulated:
        return

    lock_spools(session, reservations.spools_of_run(session, attempt.planned_run_id))
    changed = reservations.close_reservations(
        session,
        attempt.planned_run_id,
        reservations.ConfirmedUsage(
            attempt_id=attempt.attempt_id,
            times=AttemptTimes(attempt.started_at, attempt.ended_after, attempt.effective_at),
            lines=_active_lines(session, attempt.attempt_id),
        ),
    )

    if changed:
        mark_stock_changed(session, changed)

        if record_event:
            reservations.record_run_closed(session, attempt.planned_run_id)


def _record_settlement(
    session: Session, actor: Actor, attempt: AttemptUsage, spools: dict[UUID, Spool]
) -> None:
    """One event per settlement, whatever the number of spools."""
    parts = []

    for line in _active_lines(session, attempt.attempt_id):
        source = "an unknown spool" if line.spool_id is None else _label(session, line.spool_id)
        amount = "an unknown amount" if line.grams is None else grams_text(line.grams)
        parts.append(f"{amount} from {source}")

    if attempt.simulated:
        action, prefix = "ledger.simulated", "Simulated print, no spool changed"
    elif attempt.settlement_number == 1:
        action, prefix = "ledger.consumed", "Confirmed usage"
    else:
        action, prefix = "ledger.corrected", "Corrected usage"

    number = attempt.settlement_number
    books = {} if attempt.simulated else load_books(session, spools)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="attempt",
            target_id=attempt.attempt_id,
            summary=f"{prefix}: {', '.join(parts)}.",
            changes={
                "settlement_number": {"from": number - 1 or None, "to": number},
                "balances": {
                    "from": None,
                    "to": {
                        book.spool.code: None
                        if book.balance.net_g is None
                        else format_decimal(book.balance.net_g)
                        for book in books.values()
                    },
                },
            },
        ),
    )


def _label(session: Session, spool_id: UUID) -> str:
    return session.get_one(Spool, spool_id).label


# --- Linking to a planned run -------------------------------------------------------------------


def link_run(session: Session, attempt_id: UUID, planned_run_id: UUID) -> None:
    """The attempt turned out to be this planned run. Repeating it changes nothing.

    When the attempt is already settled, the run's reservation is closed in the same transaction.
    """
    with session.begin_nested():
        attempt = _lock_attempt(session, attempt_id)

        if _link(session, attempt, planned_run_id):
            _close_run(session, attempt, record_event=True)


def unlink_run(session: Session, attempt_id: UUID, planned_run_id: UUID) -> None:
    """The link was wrong: restore the run's reservation and keep the attempt's settlement.

    Does nothing when the two are not linked. Raises ConflictError (``not_enough_filament``) when
    the filament has been promised elsewhere.
    """
    with session.begin_nested():
        attempt = _lock_attempt(session, attempt_id)

        if attempt.planned_run_id != planned_run_id:
            return

        attempt.planned_run_id = None

        # A simulated print never touched the reservation, so there is nothing to restore.
        if attempt.simulated:
            return

        reservations.lock_runs(session, [planned_run_id])
        lock_spools(session, reservations.spools_of_run(session, planned_run_id))
        restored = reservations.restore_reservations(session, planned_run_id, attempt_id)

        if restored:
            mark_stock_changed(session, restored)
            reservations.record_run_restored(session, planned_run_id)


def _link(session: Session, attempt: AttemptUsage, planned_run_id: UUID | None) -> bool:
    """Returns True when the link is new. Holds the lock on the linked run afterwards."""
    if planned_run_id is None or attempt.planned_run_id == planned_run_id:
        if attempt.planned_run_id is not None:
            reservations.lock_runs(session, [attempt.planned_run_id])
        return False

    if attempt.planned_run_id is not None:
        raise ConflictError(
            "This print is already matched to another planned print. Undo that match first.",
            code="attempt_already_linked",
        )

    reservations.lock_runs(session, [planned_run_id])
    other = session.scalar(
        select(AttemptUsage.attempt_id).where(AttemptUsage.planned_run_id == planned_run_id)
    )

    if other is not None:
        raise ConflictError(
            "Another print is already matched to this planned print.",
            code="run_already_linked",
            context={"attempt_id": str(other)},
        )

    attempt.planned_run_id = planned_run_id
    session.flush()

    return True


# --- Rows ---------------------------------------------------------------------------------------


def _lock_attempt(session: Session, attempt_id: UUID) -> AttemptUsage:
    """The attempt's row, created when this module first hears of it. Always the first lock."""
    now = utc_now()
    session.execute(
        insert(AttemptUsage)
        .values(
            attempt_id=attempt_id,
            simulated=False,
            settlement_number=0,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=[AttemptUsage.attempt_id])
    )

    return session.scalars(
        select(AttemptUsage)
        .where(AttemptUsage.attempt_id == attempt_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()


def _active_lines(session: Session, attempt_id: UUID) -> Sequence[SettlementLine]:
    return session.scalars(
        select(SettlementLine)
        .where(SettlementLine.attempt_id == attempt_id, SettlementLine.superseded_by_id.is_(None))
        .order_by(SettlementLine.channel, SettlementLine.id)
        .execution_options(populate_existing=True)
    ).all()


def _entries_of(session: Session, line_ids: Iterable[UUID]) -> Sequence[LedgerEntry]:
    """The entries that deducted these lines, without the ones that compensate."""
    return session.scalars(
        select(LedgerEntry)
        .where(LedgerEntry.settlement_line_id.in_(set(line_ids)), LedgerEntry.reverses_id.is_(None))
        .order_by(LedgerEntry.id)
    ).all()


# --- Result -------------------------------------------------------------------------------------


def _describe(session: Session, attempt_id: UUID, changed: bool) -> SettlementResult:
    attempt = session.get_one(AttemptUsage, attempt_id)
    lines = _active_lines(session, attempt_id)
    spool_ids = {line.spool_id for line in lines if line.spool_id is not None}
    books = load_books(session, spool_ids)
    entries = _entries_of(session, {line.id for line in lines})
    described = []

    for line in lines:
        book = None if line.spool_id is None else books[line.spool_id]
        reading = None if book is None else book.reading
        occurred = [entry.occurred_at for entry in entries if entry.settlement_line_id == line.id]
        described.append(
            SettledLine(
                spool_id=line.spool_id,
                channel=line.channel,
                grams=line.grams,
                effect=_effect(attempt, line, occurred, reading),
                net_g=None if book is None else book.balance.net_g,
            )
        )

    return SettlementResult(
        number=attempt.settlement_number,
        changed=changed,
        complete=is_complete(lines),
        lines=tuple(described),
    )


def _effect(
    attempt: AttemptUsage,
    line: SettlementLine,
    occurred: Sequence[datetime],
    reading: WeighIn | None,
) -> LineEffect:
    if attempt.simulated:
        return LineEffect.HISTORY_ONLY
    if line.grams is None:
        return LineEffect.UNKNOWN_GRAMS
    if line.spool_id is None:
        return LineEffect.HISTORY_ONLY

    assert attempt.effective_at is not None  # noqa: S101 - set at the first settlement
    took_effect_at = max(occurred, default=attempt.effective_at)

    if is_contained(took_effect_at, reading):
        return LineEffect.ALREADY_WEIGHED

    return LineEffect.DEDUCTED


def is_complete(lines: Iterable[SettlementLine]) -> bool:
    return all(line.grams is not None and line.spool_id is not None for line in lines)
