"""Changes by hand, and the ledger that explains a balance step by step."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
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
from filamentry.spools.books import SpoolBook, changes_by_hand, counts, load_book
from filamentry.spools.contracts import ReservationState
from filamentry.spools.free_filament_order import Order
from filamentry.spools.free_filament_types import Change
from filamentry.spools.inputs import exact_grams, grams_change, grams_text, past_instant
from filamentry.spools.measuring import change_order, entry_order
from filamentry.spools.models import (
    AttemptUsage,
    LedgerEntry,
    SettlementLine,
    SettlementRow,
    Spool,
    WeighIn,
)
from filamentry.spools.print_facts import spool_for_line
from filamentry.spools.print_rows import load_prints
from filamentry.spools.print_spools import SpoolInPrint
from filamentry.spools.stock import lock_spool, mark_stock_changed, refuse_retired
from filamentry.spools.weighing import checked_note

# --- Changes by hand ----------------------------------------------------------------------------


def adjust_spool(session: Session, actor: Actor, spool_id: UUID, new: NewAdjustment) -> UUID:
    """Filament added or thrown away, with an optional note. Returns the ledger entry.

    Unlike the usage of a real print, a change by hand cannot take more than is left. A wrong
    number is not a change by hand but a new amount: ``record_reading`` with ``corrects_amount``.
    """
    change_g = _signed_change(new)
    note = checked_note(new.reason)
    spool = lock_spool(session, spool_id)
    refuse_retired(spool)
    before = load_book(session, spool_id)
    left_g = before.free.net_g

    if left_g is None:
        raise _amount_unknown(spool)

    if new.place_at is not None and not spool.simulated:
        raise InvalidInputError("Only a sample spool goes by the clock of the recording.")

    happened_at = past_instant(new.occurred_at, utc_now())
    # Its place in the history, which decides whether a weigh-in already contains it.
    occurred_at = new.place_at or happened_at
    # At the same moment the one that is saved last counts, and that is this one.
    counts = before.reading is None or occurred_at >= before.reading.place_at

    if counts and change_g < 0 and left_g + change_g < 0:
        raise InvalidInputError(
            f"That is more than the {grams_text(max(left_g, Decimal(0)))} left on {spool.label}.",
            code="more_than_left",
        )

    entry = LedgerEntry(
        spool_id=spool_id,
        kind=new.kind,
        grams=change_g,
        occurred_at=occurred_at,
        provenance=Provenance.MANUAL,
        reason=note,
    )
    session.add(entry)
    mark_stock_changed(session, [spool_id])
    after = load_book(session, spool_id)

    _record_adjustment(session, actor, before, after, entry, happened_at, counts=counts)

    return entry.id


def _amount_unknown(spool: Spool) -> ConflictError:
    return ConflictError(
        f"Nobody knows how much is left on {spool.label}. Weigh it first.", code="amount_unknown"
    )


def _record_adjustment(
    session: Session,
    actor: Actor,
    before: SpoolBook,
    after: SpoolBook,
    entry: LedgerEntry,
    happened_at: datetime,
    *,
    counts: bool,
) -> None:
    spool = after.spool
    kind = EntryKind(entry.kind)
    assert before.free.net_g is not None  # noqa: S101 - an unknown amount was refused
    assert after.free.net_g is not None  # noqa: S101 - a change by hand never makes it unknown
    words = history_text.amount_adjusted(
        actor,
        spool,
        history_text.AdjustedAmount(
            kind=kind,
            grams=entry.grams,
            before_g=before.free.net_g,
            after_g=after.free.net_g,
            counts=counts,
            note=entry.reason or "",
            occurred_at=happened_at,
        ),
    )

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
            changes={"net_g": grams_change(before.free.net_g, after.free.net_g)},
            facts={"kind": kind.value, "ledger_entry_id": str(entry.id)},
            # Filament thrown away or added can still be taken back after a newer weighing.
            undo=history.while_unchanged(history.exists(spool.id)),
        ),
    )


def _signed_change(new: NewAdjustment) -> Decimal:
    grams = exact_grams(new.grams, "amount")

    if new.kind is EntryKind.USAGE:
        raise InvalidInputError("The usage of a print is confirmed with the print.")
    if new.kind is EntryKind.CORRECTION:
        raise InvalidInputError("Weigh the spool, or type what is left, to correct its number.")
    if grams <= 0:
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
        net_g=book.free.net_g,
        reserved_g=book.free.reserved_g,
        available_g=book.free.new_plates_g,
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
            already_weighed=not any(
                known.counts
                for known in book.free.holds
                if (known.planned_run_id, known.channel) == (hold.planned_run_id, hold.channel)
            ),
        )


def _ledger_steps(session: Session, book: SpoolBook) -> list[LedgerStep]:
    """All readings and entries in the order they took effect, with the running balance.

    One spool has at most a few hundred, so they are read together: the balance at any step
    depends on everything before it.
    """
    spool_id = book.spool.id
    readings = session.scalars(select(WeighIn).where(WeighIn.spool_id == spool_id, counts())).all()
    entries = _entries(session, spool_id)

    # At the same moment a print comes before the reading, because the reading contains it.
    ordered: list[tuple[tuple[datetime, bool, datetime, UUID], WeighIn | _Entry]] = [
        *(((row.place_at, True, row.created_at, row.id), row) for row in readings),
        *((entry.position, entry) for entry in entries),
    ]
    ordered.sort(key=lambda item: item[0])

    steps: list[LedgerStep] = []
    balance_g: Decimal | None = None
    last: WeighIn | None = None

    for _, row in ordered:
        if isinstance(row, WeighIn):
            steps.append(_reading_step(row, book.reading, balance_g))
            balance_g = row.net_g
            last = row
            continue

        comes_off = last is None or row.order_against(last) is Order.AFTER_ANCHOR

        if balance_g is not None and comes_off:
            balance_g += row.entry.grams

        is_since_latest = (
            last is not None and book.reading is not None and last.id == book.reading.id
        )
        steps.append(
            _entry_step(row.entry, row.settlement, balance_g, counts=is_since_latest and comes_off)
        )

    return steps


@dataclass(frozen=True)
class _Print:
    """The confirmation that an entry belongs to."""

    line: SettlementLine
    settlement: SettlementRow
    attempt: AttemptUsage
    spool: SpoolInPrint | None = None


@dataclass(frozen=True)
class _Entry:
    """A ledger entry, and what it was: a change by hand, or the use of a print."""

    entry: LedgerEntry
    cause: Change | _Print

    @property
    def settlement(self) -> SettlementRow | None:
        return self.cause.settlement if isinstance(self.cause, _Print) else None

    @property
    def position(self) -> tuple[datetime, bool, datetime, UUID]:
        """Between the readings. What was changed by hand goes by when it was saved, as they do."""
        entry, cause = self.entry, self.cause

        if isinstance(cause, _Print):
            return entry.occurred_at, False, entry.created_at, entry.id

        return entry.occurred_at, True, cause.saved_at or entry.created_at, entry.id

    def order_against(self, reading: WeighIn) -> Order:
        if isinstance(self.cause, _Print):
            return entry_order(
                self.entry, self.cause.line, self.cause.attempt, reading, self.cause.spool
            )

        return change_order(self.cause, reading)


def _entries(session: Session, spool_id: UUID) -> list[_Entry]:
    of_prints = session.execute(
        select(LedgerEntry, SettlementLine, SettlementRow, AttemptUsage)
        .join(SettlementLine, SettlementLine.id == LedgerEntry.settlement_line_id)
        .join(SettlementRow, SettlementRow.id == SettlementLine.settlement_id)
        .join(AttemptUsage, AttemptUsage.attempt_id == SettlementLine.attempt_id)
        .where(LedgerEntry.spool_id == spool_id)
    ).all()
    rows = load_prints(
        session,
        [AttemptUsage.attempt_id.in_({attempt.attempt_id for _, _, _, attempt in of_prints})],
    )
    filaments = {
        attempt_id: rows.filaments_of(attempt) for attempt_id, attempt in rows.attempts.items()
    }
    by_hand = session.scalars(
        select(LedgerEntry).where(
            LedgerEntry.spool_id == spool_id, LedgerEntry.settlement_line_id.is_(None)
        )
    ).all()

    return [
        *(
            _Entry(
                entry,
                _Print(
                    line,
                    settlement,
                    attempt,
                    spool_for_line(line, filaments[attempt.attempt_id], [settlement]),
                ),
            )
            for entry, line, settlement, attempt in of_prints
        ),
        *(_Entry(entry, change) for entry, change in changes_by_hand(by_hand)),
    ]


def _reading_step(row: WeighIn, latest: WeighIn | None, before_g: Decimal | None) -> LedgerStep:
    assert row.net_g is not None  # noqa: S101 - only readings that count are listed

    return LedgerStep(
        id=row.id,
        kind=None,
        occurred_at=row.measured_at,
        recorded_at=row.created_at,
        grams=None if before_g is None else row.net_g - before_g,
        balance_g=row.net_g,
        counts=latest is not None and row.id == latest.id,
        provenance=Provenance.MANUAL if row.is_rough else Provenance.MEASURED,
        gross_g=row.gross_g,
        tare_g=None if row.tare is None else row.tare.tare_g,
    )


def _entry_step(
    row: LedgerEntry,
    settlement: SettlementRow | None,
    balance_g: Decimal | None,
    *,
    counts: bool,
) -> LedgerStep:
    return LedgerStep(
        id=row.id,
        kind=EntryKind(row.kind),
        occurred_at=row.occurred_at,
        recorded_at=row.created_at,
        grams=row.grams,
        balance_g=balance_g,
        counts=counts,
        provenance=Provenance(row.provenance),
        reason=row.reason,
        attempt_id=None if settlement is None else settlement.attempt_id,
        settlement_number=None if settlement is None else settlement.number,
        reverses_id=row.reverses_id,
    )
