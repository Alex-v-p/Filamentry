"""Undoing what this module wrote in the history, and putting it back.

An undo takes back a fact, and the amounts follow: they are worked out from what is left. So it
counts from the moment of the entry it takes back, and a newer weighing stays as it is.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEntry, ActivityEvent, Actor, Wording
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.spools import slots
from filamentry.spools.administration import EntryKind
from filamentry.spools.attempts import active_lines, lock_attempt
from filamentry.spools.books import load_books
from filamentry.spools.catalogue import save_with_unique_label
from filamentry.spools.contracts import (
    SETTLEMENT_NUMBER_FACT,
    AttemptTimes,
    Settlement,
    UsageLine,
)
from filamentry.spools.history_contracts import UndoOutcome
from filamentry.spools.history_format import balances, joined, spool_item
from filamentry.spools.inputs import grams_change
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
from filamentry.spools.print_contracts import SpoolChange
from filamentry.spools.savepoints import leaving_nothing
from filamentry.spools.settlements import as_usage, settle_now
from filamentry.spools.stock import lock_spools_in_use, mark_stock_changed
from filamentry.spools.stock_watch import StockWatch


@dataclass(frozen=True)
class _Step:
    """One undo. ``original`` is the entry that everything started from, ``is_undo`` False puts
    back what an earlier undo took away."""

    original: ActivityEntry
    is_undo: bool

    @property
    def facts(self) -> Mapping[str, Any]:
        return self.original.facts


def preview_undo(session: Session, event_id: UUID) -> UndoOutcome:
    """What undoing this entry would do, or the refusal. Writes nothing."""
    with leaving_nothing(session):
        return _take_back(session, _step(session, event_id))


def undo(session: Session, actor: Actor, event_id: UUID) -> UndoOutcome:
    """Undoes an entry of this module. Undoing an undo puts it back.

    Raises ConflictError: ``already_undone``, ``cannot_be_undone`` with the reason, or
    ``not_undone_here`` for an entry of another module.
    """
    step = _step(session, event_id)
    outcome = _take_back(session, step)
    recorded = _record(session, actor, event_id, step, outcome)

    return replace(outcome, event_id=recorded)


def _step(session: Session, event_id: UUID) -> _Step:
    entry = activity.require_undoable(session, event_id)
    is_undo = True

    while entry.undoes_event_id is not None:
        entry = activity.get_event(session, entry.undoes_event_id)
        is_undo = not is_undo

    if entry.action not in _HOW:
        raise ConflictError("This can't be undone here.", code="not_undone_here")

    return _Step(entry, is_undo)


def _take_back(session: Session, step: _Step) -> UndoOutcome:
    """Prints are locked before slots and spools, as everywhere."""
    if step.original.action == "ledger.corrected":
        assert step.original.target_id is not None  # noqa: S101 - it is about a print
        lock_attempt(session, step.original.target_id)

    slots.lock_slots(session)
    named = {item.id for item in step.original.items if item.kind == "spool"}
    existing = set(session.scalars(select(Spool.id).where(Spool.id.in_(named))))
    lock_spools_in_use(session, existing)
    before = load_books(session, existing)

    with StockWatch(session):
        _HOW[step.original.action](session, step)
        session.flush()

    after = load_books(session, existing)

    return UndoOutcome(
        event_id=None,
        amounts=tuple(
            SpoolChange(spool_id, before[spool_id].free.net_g, after[spool_id].free.net_g)
            for spool_id in sorted(existing)
        )
        if step.original.action in _CHANGES_AMOUNTS
        else (),
        back_in_slot=_back_in_slot(session, step),
    )


# --- Per kind of entry ----------------------------------------------------------------------------


def _weigh_in(session: Session, step: _Step) -> None:
    """Also the empty weight that was saved with it."""
    reading = session.get_one(WeighIn, UUID(step.facts["weigh_in_id"]))
    reading.undone_at = utc_now() if step.is_undo else None

    if (tare_id := step.facts.get("tare_id")) is None:
        return

    tare = session.get_one(Tare, UUID(tare_id))
    tare.undone_at = reading.undone_at
    waiting = session.scalars(
        select(WeighIn).where(
            WeighIn.id.in_([UUID(one) for one in step.facts.get("weighings_that_waited", [])])
        )
    )

    for other in waiting:
        other.tare = None if step.is_undo else tare


def _adjustment(session: Session, step: _Step) -> None:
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


def _tare(session: Session, step: _Step) -> None:
    corrected = session.get_one(Tare, UUID(step.facts["tare_id"]))
    corrected.undone_at = utc_now() if step.is_undo else None

    for reading_id, tare_id in step.facts["tares_before"].items():
        reading = session.get_one(WeighIn, UUID(reading_id))
        earlier = None if tare_id is None else session.get_one(Tare, UUID(tare_id))
        reading.tare = earlier if step.is_undo else corrected


def _description(session: Session, step: _Step) -> None:
    assert step.original.target_id is not None  # noqa: S101 - it is about a spool
    spool = session.get_one(Spool, step.original.target_id)

    for name, value in step.original.changes.items():
        wanted = value["from" if step.is_undo else "to"]
        is_number = name in ("price", "bought_net_g") and wanted is not None
        setattr(spool, name, Decimal(wanted) if is_number else wanted)

    save_with_unique_label(session, spool)
    mark_stock_changed(session, [spool.id])


def _used_up(session: Session, step: _Step) -> None:
    for spool_id in step.facts["spool_ids"]:
        spool = session.get_one(Spool, UUID(spool_id))
        spool.retired_at = None if step.is_undo else utc_now()
        save_with_unique_label(session, spool)

    # Only into a slot that is still empty.
    _slot_rows(session, step, only_if_free=True)
    mark_stock_changed(session, [UUID(spool_id) for spool_id in step.facts["spool_ids"]])


def _in_use_again(session: Session, step: _Step) -> None:
    spool = session.get_one(Spool, UUID(step.facts["spool_ids"][0]))
    spool.retired_at = utc_now() if step.is_undo else None

    if (label := step.original.changes.get("label")) is not None:
        spool.label = label["from" if step.is_undo else "to"]

    save_with_unique_label(session, spool)
    mark_stock_changed(session, [spool.id])


def _slot_change(session: Session, step: _Step) -> None:
    _slot_rows(session, step, only_if_free=False)


def _slot_rows(session: Session, step: _Step, *, only_if_free: bool) -> None:
    """Gives every row that the change ended or voided its old end back, or does it again."""
    now = utc_now()
    added_id = step.facts.get("interval_id")
    added = None if added_id is None else session.get_one(SlotInterval, UUID(added_id))

    # First what must go, so that two rows of one slot never overlap.
    if step.is_undo and added is not None:
        added.voided_at = now

    session.flush()

    for row_id, ended in step.facts["ended_intervals"].items():
        row = session.get_one(SlotInterval, UUID(row_id))

        if not step.is_undo:
            row.loaded_until = datetime.fromisoformat(ended["ended_at"])
        elif not only_if_free or _is_free_since(session, row):
            until = ended["until"]
            row.loaded_until = None if until is None else datetime.fromisoformat(until)

    for row_id in step.facts["voided_intervals"]:
        session.get_one(SlotInterval, UUID(row_id)).voided_at = None if step.is_undo else now

    session.flush()

    if not step.is_undo and added is not None:
        added.voided_at = None


def _is_free_since(session: Session, row: SlotInterval) -> bool:
    """Whether nobody said anything else about this slot, or this spool, after it."""
    later = select(SlotInterval.id).where(
        SlotInterval.voided_at.is_(None),
        SlotInterval.id != row.id,
        SlotInterval.loaded_from >= row.loaded_until,
        (
            (SlotInterval.printer_id == row.printer_id)
            & (SlotInterval.slot_kind == row.slot_kind)
            & SlotInterval.channel.is_not_distinct_from(row.channel)
        )
        | (SlotInterval.spool_id == row.spool_id),
    )

    return session.scalar(later.limit(1)) is None


def _slot_colour(session: Session, step: _Step) -> None:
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


def _moved_usage(session: Session, step: _Step) -> None:
    """Books the lines from before the move again, or those from after it."""
    assert step.original.target_id is not None  # noqa: S101 - it is about a print
    attempt = lock_attempt(session, step.original.target_id)
    number = step.facts[SETTLEMENT_NUMBER_FACT] - (1 if step.is_undo else 0)
    lines = _lines_at(session, attempt.attempt_id, number)

    if set(lines) == {as_usage(line) for line in active_lines(session, attempt.attempt_id)}:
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
            corrects=attempt.settlement_number,
            simulated=attempt.simulated,
            record_event=False,
        ),
    )


def _lines_at(session: Session, attempt_id: UUID, number: int) -> tuple[UsageLine, ...]:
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
        as_usage(line)
        for line in lines
        if numbers[line.settlement_id] <= number
        and (line.superseded_by_id is None or numbers[line.superseded_by_id] > number)
    )


_HOW: Mapping[str, Callable[[Session, _Step], None]] = {
    "spool.weighed": _weigh_in,
    "spool.amount_estimated": _weigh_in,
    "ledger.adjusted": _adjustment,
    "spool.tare_corrected": _tare,
    "spool.updated": _description,
    "spool.retired": _used_up,
    "spool.restored": _in_use_again,
    "slot.assigned": _slot_change,
    "slot.cleared": _slot_change,
    "slot.kept": _slot_colour,
    "ledger.corrected": _moved_usage,
}

_CHANGES_AMOUNTS = {
    "spool.weighed",
    "spool.amount_estimated",
    "ledger.adjusted",
    "spool.tare_corrected",
    "ledger.corrected",
}


# --- What it did ----------------------------------------------------------------------------------


def _back_in_slot(session: Session, step: _Step) -> tuple[tuple[UUID, bool], ...]:
    if step.original.action != "spool.retired" or not step.is_undo:
        return ()

    rows = [session.get_one(SlotInterval, UUID(row_id)) for row_id in step.facts["ended_intervals"]]

    return tuple(
        (row.spool_id, row.loaded_until is None) for row in rows if row.spool_id is not None
    )


def _record(
    session: Session, actor: Actor, event_id: UUID, step: _Step, outcome: UndoOutcome
) -> UUID:
    original = step.original
    words = activity.undo_text(
        session, event_id, thing=_thing(session, step), change=_amounts_text(session, outcome)
    )
    changes = {}

    if len(outcome.amounts) == 1:
        [amount] = outcome.amounts
        changes["net_g"] = grams_change(amount.net_g_before, amount.net_g_after)

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=f"{original.action.split('.')[0]}.{'undone' if step.is_undo else 'put_back'}",
            target_type=original.target_type,
            target_id=original.target_id,
            target_label=original.target_label,
            sentence=words.sentence,
            detail=words.detail,
            changes=changes,
            undoes_event_id=event_id,
        ),
    )


def _thing(session: Session, step: _Step) -> Wording | None:
    """ "the weighing of White W-02" (D9). None: the entry's own sentence says it."""
    names = {
        "spool.weighed": "weighing",
        "spool.tare_corrected": "correction",
    }
    name = names.get(step.original.action)

    if step.facts.get("kind") == EntryKind.CORRECTION:
        name = "correction"

    if name is None or step.original.target_id is None:
        return None

    return t"the {name} of {spool_item(session.get_one(Spool, step.original.target_id))}"


def _amounts_text(session: Session, outcome: UndoOutcome) -> Wording | None:
    """What is left on each spool, old to new. The same: a newer weighing already has it."""
    if not outcome.amounts:
        return None

    if all(one.net_g_before == one.net_g_after for one in outcome.amounts):
        return "No change."

    changed = {
        one.spool_id: session.get_one(Spool, one.spool_id)
        for one in outcome.amounts
        if one.net_g_before != one.net_g_after
    }

    return joined(
        balances(
            changed,
            {one.spool_id: one.net_g_before for one in outcome.amounts},
            {one.spool_id: one.net_g_after for one in outcome.amounts},
        )
    )
