"""Changes by hand, and the ledger that explains a balance step by step."""

from collections.abc import Iterable, Sequence
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.signals import Provenance
from filamentry.spools import history, history_text
from filamentry.spools.administration import (
    BalanceExplanation,
    EntryKind,
    LedgerStep,
    NewAdjustment,
    SpoolReservation,
)
from filamentry.spools.balance import is_already_weighed, is_contained
from filamentry.spools.contracts import AmountState, ReservationState
from filamentry.spools.inputs import exact_grams, grams_change, grams_text, past_instant
from filamentry.spools.models import LedgerEntry, SettlementLine, SettlementRow, WeighIn
from filamentry.spools.stock import (
    SpoolBook,
    load_book,
    lock_spool,
    mark_stock_changed,
    refuse_retired,
)

# --- Changes by hand ----------------------------------------------------------------------------


def adjust_spool(session: Session, actor: Actor, spool_id: UUID, new: NewAdjustment) -> UUID:
    """A receipt, a disposal or a manual correction, always with a reason.

    Unlike the usage of a real print, a change by hand cannot take more than is left.
    """
    change_g = _signed_change(new)
    reason = new.reason.strip()

    if not reason:
        raise InvalidInputError("Give a reason, so the change makes sense later.")

    spool = lock_spool(session, spool_id)
    refuse_retired(spool)
    before = load_book(session, spool_id)

    if before.balance.net_g is None:
        raise ConflictError(
            f"Nobody knows how much is left on {spool.label}. Weigh it first.",
            code="amount_unknown",
        )

    occurred_at = past_instant(new.occurred_at, utc_now())
    counts = not is_contained(occurred_at, before.reading)

    if counts and change_g < 0 and before.balance.net_g + change_g < 0:
        raise InvalidInputError(
            f"That is more than the {grams_text(before.balance.net_g)} left on {spool.label}.",
            code="more_than_left",
        )

    entry = LedgerEntry(
        spool_id=spool_id,
        kind=new.kind,
        grams=change_g,
        occurred_at=occurred_at,
        provenance=Provenance.MANUAL,
        reason=reason,
    )
    session.add(entry)
    mark_stock_changed(session, [spool_id])
    after = load_book(session, spool_id)

    _record_adjustment(session, actor, before, after, entry, counts=counts)

    return entry.id


def _record_adjustment(
    session: Session,
    actor: Actor,
    before: SpoolBook,
    after: SpoolBook,
    entry: LedgerEntry,
    *,
    counts: bool,
) -> None:
    spool = after.spool
    kind = EntryKind(entry.kind)
    assert before.balance.net_g is not None  # noqa: S101 - an unknown amount was refused
    assert after.balance.net_g is not None  # noqa: S101 - a change by hand never makes it unknown
    words = history_text.amount_adjusted(
        actor,
        spool,
        history_text.AdjustedAmount(
            kind=kind,
            grams=entry.grams,
            before_g=before.balance.net_g,
            after_g=after.balance.net_g,
            counts=counts,
            note=entry.reason or "",
            occurred_at=entry.occurred_at,
        ),
    )

    undo = history.while_unchanged()
    ends_undo: dict[str, str] = {}
    corrected = None

    # Only a corrected amount says what is really left. Filament thrown away or added can still be
    # taken back after a newer weighing.
    if kind is EntryKind.CORRECTION and counts:
        anchor = history.anchor(spool.id)
        undo = history.while_unchanged(anchor)
        ends_undo = {anchor: history.CORRECTED_SINCE}
        assert before.reading is not None  # noqa: S101 - the amount is known
        corrected = history.entry_of_reading(session, before.reading)

    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="ledger.adjusted",
            target_type="spool",
            target_id=spool.id,
            target_label=spool.label,
            sentence=words.sentence,
            detail=words.detail,
            items=words.items,
            changes={"net_g": grams_change(before.balance.net_g, after.balance.net_g)},
            facts={"kind": kind.value, "ledger_entry_id": str(entry.id)},
            corrects_event_id=corrected.id if corrected else None,
            undo=undo,
            ends_undo=ends_undo,
        ),
    )


def _signed_change(new: NewAdjustment) -> Decimal:
    grams = exact_grams(new.grams, "amount")

    if new.kind is EntryKind.USAGE:
        raise InvalidInputError("The usage of a print is confirmed with the print.")
    if grams == 0 or (grams < 0 and new.kind is not EntryKind.CORRECTION):
        raise InvalidInputError("The amount must be more than 0 g.")

    return -grams if new.kind is EntryKind.DISPOSAL else grams


# --- Explaining the balance ---------------------------------------------------------------------


def explain_balance(session: Session, spool_id: UUID) -> BalanceExplanation:
    """Why the spool has this number: the latest reading and each entry after it."""
    book = load_book(session, spool_id)
    steps = _ledger_steps(session, book)
    readings = [position for position, step in enumerate(steps) if step.kind is None]
    anchor_at = readings[-1] if readings else None

    # Without a reading nothing counts yet and nothing is contained in one.
    counted: Sequence[LedgerStep] = ()
    contained: Sequence[LedgerStep] = ()

    if anchor_at is not None:
        previous_at = readings[-2] if len(readings) > 1 else -1
        counted = steps[anchor_at + 1 :]
        contained = steps[previous_at + 1 : anchor_at]

    return BalanceExplanation(
        spool_id=spool_id,
        net_g=book.balance.net_g,
        reserved_g=book.balance.reserved_g,
        available_g=book.balance.available_g,
        anchor=None if anchor_at is None else steps[anchor_at],
        counted=tuple(counted),
        contained=tuple(contained),
        reservations=tuple(_reservations(book)),
    )


def spool_ledger(
    session: Session, spool_id: UUID, *, limit: int, offset: int
) -> tuple[list[LedgerStep], int]:
    """One page of the full history, newest first, and the number of steps in total."""
    steps = _ledger_steps(session, load_book(session, spool_id))
    newest_first = steps[::-1]

    return newest_first[offset : offset + limit], len(steps)


def _reservations(book: SpoolBook) -> Iterable[SpoolReservation]:
    for hold in book.holds:
        yield SpoolReservation(
            planned_run_id=hold.planned_run_id,
            channel=hold.channel,
            label=hold.label,
            reserved_g=hold.reserved_g,
            estimate_g=hold.estimate_g,
            state=ReservationState(hold.state),
            already_weighed=is_already_weighed(hold, book.reading),
        )


def _ledger_steps(session: Session, book: SpoolBook) -> list[LedgerStep]:
    """All readings and entries in the order they took effect, with the running balance.

    One spool has at most a few hundred, so they are read together: the balance at any step
    depends on everything before it.
    """
    spool_id = book.spool.id
    readings = session.scalars(select(WeighIn).where(WeighIn.spool_id == spool_id)).all()
    entries = session.execute(
        select(LedgerEntry, SettlementRow)
        .outerjoin(SettlementLine, SettlementLine.id == LedgerEntry.settlement_line_id)
        .outerjoin(SettlementRow, SettlementRow.id == SettlementLine.settlement_id)
        .where(LedgerEntry.spool_id == spool_id)
    ).all()

    # At the same instant an entry comes before the reading, because the reading contains it.
    ordered: list[tuple[tuple[datetime, bool, UUID], WeighIn | LedgerEntry]] = [
        *(((row.measured_at, True, row.id), row) for row in readings),
        *(((entry.occurred_at, False, entry.id), entry) for entry, _ in entries),
    ]
    ordered.sort(key=lambda item: item[0])
    settlement_of = {entry.id: settlement for entry, settlement in entries}

    steps: list[LedgerStep] = []
    balance_g: Decimal | None = None

    for _, row in ordered:
        if isinstance(row, WeighIn):
            steps.append(_reading_step(row, book.reading, balance_g))
            balance_g = row.net_g
            continue

        if balance_g is not None:
            balance_g += row.grams
        steps.append(_entry_step(row, settlement_of[row.id], book.reading, balance_g))

    return steps


def _reading_step(row: WeighIn, latest: WeighIn | None, before_g: Decimal | None) -> LedgerStep:
    measured = row.amount_state is AmountState.MEASURED

    return LedgerStep(
        id=row.id,
        kind=None,
        occurred_at=row.measured_at,
        recorded_at=row.created_at,
        grams=None if before_g is None else (row.net_g or Decimal(0)) - before_g,
        balance_g=row.net_g,
        counts=latest is not None and row.id == latest.id,
        provenance=Provenance.MEASURED if measured else Provenance.MANUAL,
        gross_g=row.gross_g,
        tare_g=None if row.tare is None else row.tare.tare_g,
    )


def _entry_step(
    row: LedgerEntry,
    settlement: SettlementRow | None,
    latest: WeighIn | None,
    balance_g: Decimal | None,
) -> LedgerStep:
    return LedgerStep(
        id=row.id,
        kind=EntryKind(row.kind),
        occurred_at=row.occurred_at,
        recorded_at=row.created_at,
        grams=row.grams,
        balance_g=balance_g,
        counts=latest is not None and not is_contained(row.occurred_at, latest),
        provenance=Provenance(row.provenance),
        reason=row.reason,
        attempt_id=None if settlement is None else settlement.attempt_id,
        settlement_number=None if settlement is None else settlement.number,
        reverses_id=row.reverses_id,
    )
