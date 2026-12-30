"""How each kind of entry of this module is taken back, and done again.

Every function handles both directions: ``UndoStep.is_undo`` says which one.
"""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, OWNER, ActivityEntry
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.spools import history
from filamentry.spools.administration import EntryKind
from filamentry.spools.attempts import active_lines, lock_attempt
from filamentry.spools.books import in_order
from filamentry.spools.catalogue import save_with_unique_label
from filamentry.spools.contracts import (
    SETTLEMENT_NUMBER_FACT,
    AttemptTimes,
    Settlement,
    UsageLine,
)
from filamentry.spools.forms_shown import slot_line_ids, uncertain_line_ids
from filamentry.spools.left_slots import emptied_after
from filamentry.spools.measuring import counted_readings
from filamentry.spools.models import (
    LedgerEntry,
    SettlementLine,
    SettlementRow,
    SlotColour,
    SlotInterval,
    Spool,
    Tare,
    WeighIn,
)
from filamentry.spools.partial_usage import as_usage
from filamentry.spools.print_contracts import VoidReason
from filamentry.spools.reopened_prints import take_back_reopening, with_open_lines
from filamentry.spools.settlements import settle_now
from filamentry.spools.slot_history import EMPTIED_INTERVALS_FACT
from filamentry.spools.stock import current_tares, mark_stock_changed, refuse_retired
from filamentry.spools.used_up import TakenOut, take_out_of_use
from filamentry.spools.voiding import void_usage


@dataclass(frozen=True)
class UndoStep:
    """One undo. ``original`` is the entry that everything started from, ``is_undo`` False puts
    back what an earlier undo took away. ``demo_now`` is the clock of the recorded demo.
    ``newer_facts``: of the step that is undone now, when it did something else than ``original``:
    a spool that was marked as used up again can have left another slot."""

    original: ActivityEntry
    is_undo: bool
    demo_now: datetime | None = None
    newer_facts: Mapping[str, Any] = field(default_factory=dict)

    @property
    def facts(self) -> Mapping[str, Any]:
        return {**self.original.facts, **self.newer_facts}


def _weigh_in(session: Session, step: UndoStep) -> None:
    """Also the empty weight that was saved with it."""
    if "placed_reading_id" in step.facts:
        reading = session.get_one(WeighIn, UUID(step.facts["placed_reading_id"]))
        if reading.undone_at is not None:
            raise ConflictError(
                "Restore this weighing before changing its time.", code="cannot_be_undone"
            )
        timing = step.facts["timing_before" if step.is_undo else "timing_after"]
        reading.place_at = datetime.fromisoformat(timing["place_at"])
        reading.relation = timing["relation"]
        reading.not_counted = timing["not_counted"]
        reading.during_attempt_id = UUID(timing["attempt_id"]) if timing["attempt_id"] else None
        return

    reading = session.get_one(WeighIn, UUID(step.facts["weigh_in_id"]))
    reading.undone_at = utc_now() if step.is_undo else None

    # The empty weight was changed while the weighing was undone, to more than the scale showed.
    if not step.is_undo and reading.below_tare and not step.facts.get("weight_only"):
        raise ConflictError(
            "This can't be put back any more, because the weight is less than the empty spool.",
            code="cannot_be_undone",
            context={"reason": history.CORRECTED_SINCE},
        )

    _keep_or_drop_saved_tare(session, step.facts)
    _go_by_last_weighing(session, reading.spool_id)


def _go_by_last_weighing(session: Session, spool_id: UUID) -> None:
    """The saved empty weight fits the weighing that is now the last one on the scale.

    A newer weighing can have gone by another empty weight while the one of an older weighing was
    undone. Which of the two is saved changes when that newer weighing is undone or put back.
    """
    session.flush()
    last = _last_on_scale(session, spool_id)

    if last is None or last.tare is None:
        return

    last.tare.undone_at = None
    session.flush()
    saved = current_tares(session, [spool_id])[spool_id]

    # One that was told after this weighing stays.
    if saved is not last.tare and saved.created_at < last.created_at:
        saved.undone_at = utc_now()


def _last_on_scale(session: Session, spool_id: UUID) -> WeighIn | None:
    """Of the weighings that count."""
    on_scale = [one for one in counted_readings(session, spool_id) if one.tare is not None]

    return on_scale[-1] if on_scale else None


def _keep_or_drop_saved_tare(session: Session, weighing_facts: Mapping[str, Any]) -> None:
    """An empty weight that was saved with a weighing exists as long as that weighing does, or
    longer when a newer weighing goes by it. ``weighing_facts``: of the entry of the weighing.

    Putting the weighing back doesn't bring it back as the saved one when a newer weighing goes by
    another empty weight: the next weighing would show more or less filament than there is. The
    weighing itself keeps it.
    """
    if (tare_id := weighing_facts.get("tare_id")) is None:
        return

    session.flush()
    tare = session.get_one(Tare, UUID(tare_id))
    reading = session.get_one(WeighIn, UUID(weighing_facts["weigh_in_id"]))
    waited_ids = [UUID(one) for one in weighing_facts.get("weighings_that_waited", [])]
    waited = session.scalars(select(WeighIn).where(WeighIn.id.in_(waited_ids))).all()
    is_kept = reading.undone_at is None or _is_used_beside(session, tare, [reading.id, *waited_ids])

    if not is_kept:
        tare.undone_at = reading.undone_at
    elif not _newer_goes_by_another(session, reading, tare):
        tare.undone_at = None

    # A weighing that got another empty weight since, by a correction, keeps that one.
    for other in waited:
        if is_kept and other.tare is None:
            other.tare = tare
        elif not is_kept and other.tare is tare:
            other.tare = None


def _newer_goes_by_another(session: Session, reading: WeighIn, tare: Tare) -> bool:
    """Whether the last weighing on the scale that counts came after this one, with another empty
    weight."""
    last = _last_on_scale(session, reading.spool_id)

    return last is not None and last.tare is not tare and in_order(last) > in_order(reading)


def _is_used_beside(session: Session, tare: Tare, reading_ids: list[UUID]) -> bool:
    """Whether a weighing that isn't undone, other than these, has this empty weight."""
    others = select(WeighIn.id).where(
        WeighIn.tare_id == tare.id,
        WeighIn.id.not_in(reading_ids),
        WeighIn.undone_at.is_(None),
    )

    return session.scalar(others.limit(1)) is not None


def _adjustment(session: Session, step: UndoStep) -> None:
    """A corrected amount is a weigh-in. What was thrown away or added gets an entry against it."""
    if step.facts.get("kind") == EntryKind.CORRECTION:
        _weigh_in(session, step)
        return

    last = session.get_one(LedgerEntry, UUID(step.facts["ledger_entry_id"]))

    # Undone and put back before: every step stands against the one before it.
    while (
        reversal := session.scalar(select(LedgerEntry).where(LedgerEntry.reverses_id == last.id))
    ) is not None:
        last = reversal

    session.add(
        LedgerEntry(
            spool_id=last.spool_id,
            kind=last.kind,
            grams=-last.grams,
            occurred_at=last.occurred_at,
            provenance=last.provenance,
            reverses_id=last.id,
        )
    )


def _tare(session: Session, step: UndoStep) -> None:
    corrected = session.get_one(Tare, UUID(step.facts["tare_id"]))
    corrected.undone_at = utc_now() if step.is_undo else None

    for reading_id, tare_id in step.facts["tares_before"].items():
        reading = session.get_one(WeighIn, UUID(reading_id))
        earlier = None if tare_id is None else session.get_one(Tare, UUID(tare_id))
        reading.tare = earlier if step.is_undo else corrected

    if not step.is_undo:
        return

    # The weighing that brought an earlier empty weight may be undone or put back since.
    for tare_id in {one for one in step.facts["tares_before"].values() if one is not None}:
        weighing = history.entry_that_saved_tare(session, corrected.spool_id, tare_id)

        if weighing is not None and "weigh_in_id" in weighing.facts:
            _keep_or_drop_saved_tare(session, weighing.facts)


def _description(session: Session, step: UndoStep) -> None:
    assert step.original.target_id is not None  # noqa: S101 - it is about a spool
    spool = session.get_one(Spool, step.original.target_id)

    if "weigh_in_id" in step.facts:
        _weigh_in(session, step)
    elif "tares_before" in step.facts:
        _tare(session, step)

    for name, value in step.original.changes.items():
        if name == "tare_g":
            continue
        wanted = value["from" if step.is_undo else "to"]
        is_number = name in ("price", "bought_net_g") and wanted is not None
        setattr(spool, name, Decimal(wanted) if is_number else wanted)

    save_with_unique_label(session, spool)
    mark_stock_changed(session, [spool.id])


def _added(session: Session, step: UndoStep) -> TakenOut | None:
    """Keep the original row, code and entry so the spool can be restored."""
    assert step.original.target_id is not None  # noqa: S101 - a spool
    spool = session.get_one(Spool, step.original.target_id)
    if step.is_undo:
        used = session.scalar(
            select(SettlementLine.id).where(SettlementLine.spool_id == spool.id).limit(1)
        )
        if used is not None:
            raise ConflictError(
                "A print used this spool. Keep its history and mark it as used up.",
                code="cannot_be_undone",
            )
        return take_out_of_use(session, [spool], step.demo_now)

    spool.retired_at = None
    save_with_unique_label(session, spool)
    mark_stock_changed(session, [spool.id])
    return None


def _used_up(session: Session, step: UndoStep) -> TakenOut | None:
    spools = [session.get_one(Spool, UUID(spool_id)) for spool_id in step.facts["spool_ids"]]

    # A lot can have happened since the undo, so this is the same as marking them again.
    if not step.is_undo:
        return take_out_of_use(session, spools, step.demo_now)

    for spool in spools:
        spool.retired_at = None
        save_with_unique_label(session, spool)

    # Only into a slot that is still empty.
    _slot_rows(session, step, only_if_free=True)
    mark_stock_changed(session, [spool.id for spool in spools])

    return None


def _in_use_again(session: Session, step: UndoStep) -> TakenOut | None:
    spool = session.get_one(Spool, UUID(step.facts["spool_ids"][0]))
    taken_out = None

    if step.is_undo:
        taken_out = take_out_of_use(session, [spool], step.demo_now)
    else:
        spool.retired_at = None

    if (label := step.original.changes.get("label")) is not None:
        spool.label = label["from" if step.is_undo else "to"]

    save_with_unique_label(session, spool)
    mark_stock_changed(session, [spool.id])

    return taken_out


def _slot_change(session: Session, step: UndoStep) -> None:
    _slot_rows(session, step, only_if_free=False)
    take_back_reopening(session, step.original.id, step.facts, is_undo=step.is_undo)


def _slot_rows(session: Session, step: UndoStep, *, only_if_free: bool) -> None:
    """Gives every row that the change ended or voided its old end back, or does it again.

    A spool that was used up since is in no slot: an undo leaves what it was in unknown, and
    putting it back there is refused.
    """
    now = utc_now()
    added_id = step.facts.get("interval_id")
    added = None if added_id is None else session.get_one(SlotInterval, UUID(added_id))
    # Entries from before moves emptied the other slot don't have this fact.
    emptied = [
        session.get_one(SlotInterval, UUID(row_id))
        for row_id in step.facts.get(EMPTIED_INTERVALS_FACT, [])
    ]
    recorded = emptied if added is None else [added, *emptied]

    if only_if_free:
        # Something else was said about the other slots since, and that stays.
        recorded = [row for row in emptied if row.voided_at is None and row.loaded_until is None]

    changed_places = {_place(row) for row in emptied if only_if_free and row not in recorded}

    # The spool can have left the slot since because an undo marked it as used up again.
    left_empty = None if added is None else emptied_after(session, added)

    if (
        not step.is_undo
        and added is not None
        and _would_hold_used_up(session, added, added.loaded_until)
    ):
        refuse_retired(session.get_one(Spool, added.spool_id))

    # First what must go, so that two rows of one slot never overlap.
    if step.is_undo:
        for row in recorded:
            row.voided_at = now

        if left_empty is not None and left_empty.voided_at is None:
            left_empty.voided_at = now
    else:
        for row_id in step.facts["voided_intervals"]:
            session.get_one(SlotInterval, UUID(row_id)).voided_at = now

    session.flush()

    for row_id, ended in step.facts["ended_intervals"].items():
        row = session.get_one(SlotInterval, UUID(row_id))

        if not step.is_undo:
            row.end_at(datetime.fromisoformat(ended["ended_at"]))
        elif not only_if_free or (
            _place(row) not in changed_places and _is_free_since(session, row, row.loaded_until)
        ):
            until = None if ended["until"] is None else datetime.fromisoformat(ended["until"])

            if not _would_hold_used_up(session, row, until):
                row.give_back(until)

    session.flush()

    if step.is_undo:
        for row_id in step.facts["voided_intervals"]:
            row = session.get_one(SlotInterval, UUID(row_id))

            if only_if_free and (
                _place(row) in changed_places or not _is_free_since(session, row, row.loaded_from)
            ):
                continue

            if not _would_hold_used_up(session, row, row.loaded_until):
                row.give_back_whole()

    session.flush()

    if not step.is_undo:
        for row in recorded:
            row.voided_at = None

        if left_empty is not None and added is not None and added.loaded_until is not None:
            left_empty.voided_at = None


def _place(row: SlotInterval) -> tuple[UUID, str, int | None]:
    return row.printer_id, row.slot_kind, row.channel


def _would_hold_used_up(session: Session, row: SlotInterval, until: datetime | None) -> bool:
    """Whether a used up spool would be in the slot now, if the row lasted until then."""
    if until is not None or row.spool_id is None:
        return False

    return session.get_one(Spool, row.spool_id).retired_at is not None


def _is_free_since(session: Session, row: SlotInterval, since: datetime | None) -> bool:
    """Whether nobody said anything else about this slot, or this spool, from ``since`` on."""
    later = select(SlotInterval.id).where(
        SlotInterval.voided_at.is_(None),
        SlotInterval.id != row.id,
        SlotInterval.loaded_from >= since,
        (
            (SlotInterval.printer_id == row.printer_id)
            & (SlotInterval.slot_kind == row.slot_kind)
            & SlotInterval.channel.is_not_distinct_from(row.channel)
        )
        | (SlotInterval.spool_id == row.spool_id),
    )

    return session.scalar(later.limit(1)) is None


def _slot_colour(session: Session, step: UndoStep) -> None:
    printer_id = step.original.target_id
    row = session.get(SlotColour, (printer_id, step.facts["place"]))
    colour = step.original.changes["reported_colour"]["to"]

    if step.is_undo:
        if row is not None and row.reported_colour == colour:
            session.delete(row)
    elif row is None:
        session.add(
            SlotColour(
                printer_id=printer_id,
                place=step.facts["place"],
                spool_id=UUID(step.facts["spool_id"]),
                reported_colour=colour,
            )
        )


def _moved_usage(session: Session, step: UndoStep) -> None:
    """Books the lines from before the move again, or those from after it.

    A spool that the slot has beside the charged one since a newer correction gets its open line.
    """
    assert step.original.target_id is not None  # noqa: S101 - it is about a print
    attempt = lock_attempt(session, step.original.target_id)
    first = step.original.action == "ledger.consumed"
    if first and not step.facts.get("usage_only"):
        raise ConflictError("Undo this change on the print.", code="not_undone_here")

    active = active_lines(session, attempt.attempt_id)
    booked = step.facts[SETTLEMENT_NUMBER_FACT]
    if step.facts.get("usage_only"):
        # A merge or a grouped save may have its history elsewhere. Check the actual rows too.
        expected = _lines_at(session, attempt.attempt_id, booked if step.is_undo else booked - 1)
        if _owner_lines(active) != _owner_lines(expected):
            raise ConflictError(
                "This print's filament use changed. Check its current amounts first.",
                code="cannot_be_undone",
                context={"reason": CHANGED_SINCE},
            )

    if first and step.is_undo:
        void_usage(
            session,
            attempt.attempt_id,
            f"undo-use:{step.original.id}:{attempt.settlement_number}",
            because=VoidReason.UNDONE,
        )
        return

    number = booked - (1 if step.is_undo else 0)
    lines = with_open_lines(session, attempt, _lines_at(session, attempt.attempt_id, number))

    current = [as_usage(line) for line in active]
    if Counter((one.line_id, one) for one in lines) == Counter(
        (one.line_id, one) for one in current
    ):
        return

    settle_now(
        session,
        # Not recorded: the entry of the undo says who.
        OWNER,
        Settlement(
            attempt_id=attempt.attempt_id,
            planned_run_id=None,
            times=AttemptTimes(attempt.started_at, attempt.ended_after, attempt.effective_at),
            lines=lines,
            request_key="",
            corrects=attempt.settlement_number if attempt.is_settled else None,
            simulated=attempt.simulated,
            record_event=False,
            books_again=True,
        ),
    )


def _owner_lines(lines: Sequence[SettlementLine]) -> Counter[tuple[UUID, UsageLine]]:
    origins = {line.booking for line in lines}
    supplied_by_slots = slot_line_ids(origins) | uncertain_line_ids(origins)

    return Counter(
        (line.line_id, as_usage(line)) for line in lines if line.id not in supplied_by_slots
    )


def _lines_at(session: Session, attempt_id: UUID, number: int) -> tuple[SettlementLine, ...]:
    """The lines that counted after this settlement."""
    numbers = {
        row.id: row.number
        for row in session.scalars(
            select(SettlementRow).where(SettlementRow.attempt_id == attempt_id)
        )
    }
    lines = session.scalars(
        select(SettlementLine)
        .where(SettlementLine.attempt_id == attempt_id)
        .order_by(SettlementLine.id)
    )

    return tuple(
        line
        for line in lines
        if numbers[line.settlement_id] <= number
        and (line.superseded_by_id is None or numbers[line.superseded_by_id] > number)
    )


# Those that mark spools as used up again return the slots that these leave.
TAKE_BACK: Mapping[str, Callable[[Session, UndoStep], TakenOut | None]] = {
    "spool.weighed": _weigh_in,
    "spool.amount_estimated": _weigh_in,
    "ledger.adjusted": _adjustment,
    "spool.tare_corrected": _tare,
    "spool.updated": _description,
    "spool.added": _added,
    "spool.retired": _used_up,
    "spool.restored": _in_use_again,
    "slot.assigned": _slot_change,
    "slot.cleared": _slot_change,
    "slot.kept": _slot_colour,
    "ledger.corrected": _moved_usage,
    "ledger.consumed": _moved_usage,
}
