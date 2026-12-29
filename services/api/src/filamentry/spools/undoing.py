"""Undoing what this module wrote in the history, and putting it back.

An undo takes back a fact, and the amounts follow: they are worked out from what is left. So it
counts from the moment of the entry it takes back, and a newer weighing stays as it is.
"""

from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import NoResultFound
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import CHANGED_SINCE, ActivityEvent, Actor, Wording
from filamentry.core.errors import ConflictError
from filamentry.spools import slots
from filamentry.spools.administration import EntryKind
from filamentry.spools.attempts import lock_attempt
from filamentry.spools.books import load_books
from filamentry.spools.contracts import SlotKind
from filamentry.spools.history_contracts import UndoOutcome
from filamentry.spools.history_format import balances, joined, out_of_slot, spool_item
from filamentry.spools.inputs import grams_change
from filamentry.spools.models import (
    SlotInterval,
    Spool,
)
from filamentry.spools.open_lines import SpoolsThatLeft
from filamentry.spools.print_contracts import SpoolChange
from filamentry.spools.reopened_prints import (
    UncertainSlotLines,
    joined_with,
    lock_reopened,
    open_after_undo,
    prints_reopened,
    slots_before,
    starts_that_count,
)
from filamentry.spools.reservation_rows import lock_runs
from filamentry.spools.savepoints import leaving_nothing
from filamentry.spools.stock import lock_spools_in_use
from filamentry.spools.stock_watch import StockWatch
from filamentry.spools.undo_steps import TAKE_BACK, UndoStep
from filamentry.spools.used_up import TakenOut


def preview_undo(
    session: Session, event_id: UUID, *, demo_now: datetime | None = None
) -> UndoOutcome:
    """What undoing this entry would do, or the refusal. Writes nothing."""
    with leaving_nothing(session):
        outcome, _, _ = _take_back(session, _step(session, event_id, demo_now))

        return outcome


def undo(
    session: Session, actor: Actor, event_id: UUID, *, demo_now: datetime | None = None
) -> UndoOutcome:
    """Undoes an entry of this module. Undoing an undo puts it back.

    Raises ConflictError: ``already_undone``, ``cannot_be_undone`` with the reason,
    ``not_undone_here`` for an entry of another module, ``spool_retired`` when a used up spool
    would go back in a slot, or a ``UsedUpObstacle`` when a spool can't be used up again.
    ``demo_now`` is the clock of the recorded demo, for the slots of sample spools.
    """
    step = _step(session, event_id, demo_now)
    outcome, taken_out, reopened = _take_back(session, step)
    recorded = _record(session, actor, event_id, step, outcome, taken_out, reopened)

    return replace(outcome, event_id=recorded)


def prints_of_slot_undo(session: Session, event_id: UUID) -> list[UUID]:
    """The confirmed prints that undoing this entry can open or close, when it is about a slot. For
    whoever holds the prints themselves, which comes before everything that ``undo`` locks."""
    entry = activity.get_event(session, event_id)
    newer_facts = {} if entry.undoes_event_id is None else entry.facts

    while entry.undoes_event_id is not None:
        entry = activity.get_event(session, entry.undoes_event_id)

    if entry.action not in _CHANGES_SLOTS:
        return []

    return prints_reopened(session, entry.id, {**entry.facts, **newer_facts})


def _step(session: Session, event_id: UUID, demo_now: datetime | None) -> UndoStep:
    entry = activity.require_undoable(session, event_id)
    newer_facts = {} if entry.undoes_event_id is None else entry.facts
    is_undo = True

    while entry.undoes_event_id is not None:
        entry = activity.get_event(session, entry.undoes_event_id)
        is_undo = not is_undo

    if entry.action not in TAKE_BACK:
        raise ConflictError("This can't be undone here.", code="not_undone_here")

    return UndoStep(entry, is_undo, demo_now, newer_facts)


def _take_back(
    session: Session, step: UndoStep
) -> tuple[UndoOutcome, TakenOut | None, dict[str, Any]]:
    """Prints and planned runs are locked before slots and spools, as everywhere.

    Also which slots were left by spools that are marked as used up again, and the facts about
    confirmed prints that ask for another spool because of this.
    """
    reopened: dict[str, Any] = {}

    if step.original.action in ("ledger.consumed", "ledger.corrected"):
        assert step.original.target_id is not None  # noqa: S101 - it is about a print
        attempt = lock_attempt(session, step.original.target_id)

        if attempt.planned_run_id is not None:
            lock_runs(session, [attempt.planned_run_id])

    changes_slots = step.original.action in _CHANGES_SLOTS
    prints = lock_reopened(session, step.original.id, step.facts) if changes_slots else []

    slots.lock_slots(session)
    named = {item.id for item in step.original.items if item.kind == "spool"}
    existing = set(session.scalars(select(Spool.id).where(Spool.id.in_(named))))
    lock_spools_in_use(session, existing)
    before = load_books(session, existing)
    said_before = slots_before(session, step.facts) if step.is_undo and changes_slots else None
    joined_lines = joined_with(session, step.original.id, step.facts) if changes_slots else []
    left = SpoolsThatLeft(session, prints)
    uncertain = UncertainSlotLines(session, prints)

    try:
        with StockWatch(session):
            taken_out = TAKE_BACK[step.original.action](session, step)
            session.flush()

            if changes_slots:
                left.close_lines()
                reopened = open_after_undo(
                    session, step.facts, said_before, joined_lines, uncertain
                )
    except NoResultFound as missing:
        # The history normally says so itself; this is for what it can't know.
        raise ConflictError(
            "This can't be undone any more, because the spool was deleted.",
            code="cannot_be_undone",
            context={"reason": CHANGED_SINCE},
        ) from missing

    after = load_books(session, existing)
    back_since = starts_that_count(session, step.facts) if changes_slots else []

    changed_amount = step.original.action in _CHANGES_AMOUNTS or bool(
        {"weigh_in_id", "tares_before"} & step.facts.keys()
    )
    outcome = UndoOutcome(
        event_id=None,
        amounts=tuple(
            SpoolChange(spool_id, before[spool_id].free.net_g, after[spool_id].free.net_g)
            for spool_id in sorted(existing)
        )
        if changed_amount
        else (),
        back_in_slot=_back_in_slot(session, step)
        if taken_out is None
        else tuple((spool_id, False) for spool_id, rows in taken_out.left_slots.items() if rows),
        slots_back_since=min(back_since, default=None),
    )

    return outcome, taken_out, reopened


_CHANGES_AMOUNTS = {
    "spool.weighed",
    "spool.amount_estimated",
    "ledger.adjusted",
    "spool.tare_corrected",
    "ledger.corrected",
    "ledger.consumed",
}

_CHANGES_SLOTS = {"slot.assigned", "slot.cleared"}


# --- What it did ----------------------------------------------------------------------------------


def _back_in_slot(session: Session, step: UndoStep) -> tuple[tuple[UUID, bool], ...]:
    """Of a slot change only a spool that stays out, because it is used up by now."""
    was_marked_used_up = step.original.action == "spool.retired"

    if not step.is_undo or not (was_marked_used_up or step.original.action in _CHANGES_SLOTS):
        return ()

    was_open = [
        row_id for row_id, ended in step.facts["ended_intervals"].items() if ended["until"] is None
    ]
    rows = [
        session.get_one(SlotInterval, UUID(row_id))
        for row_id in (*was_open, *step.facts["voided_intervals"])
    ]
    found = [
        (row.spool_id, row.loaded_until is None and row.voided_at is None)
        for row in rows
        if row.spool_id is not None
    ]

    if was_marked_used_up:
        return tuple(found)

    return tuple(
        (spool_id, is_back)
        for spool_id, is_back in found
        if not is_back and session.get_one(Spool, spool_id).retired_at is not None
    )


def _record(
    session: Session,
    actor: Actor,
    event_id: UUID,
    step: UndoStep,
    outcome: UndoOutcome,
    taken_out: TakenOut | None,
    reopened: dict[str, Any],
) -> UUID:
    original = step.original
    change = _amounts_text(session, outcome)

    if taken_out is not None:
        change = _left_slots_text(session, taken_out)

    words = activity.undo_text(session, event_id, thing=_thing(session, step), change=change)
    changes = {}
    subject = "spool"

    if original.action.startswith("ledger."):
        subject = "ledger"
    elif original.action.startswith("slot."):
        subject = "slot"

    if len(outcome.amounts) == 1:
        [amount] = outcome.amounts
        changes["net_g"] = grams_change(amount.net_g_before, amount.net_g_after)

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=f"{subject}.{'undone' if step.is_undo else 'put_back'}",
            target_type=original.target_type,
            target_id=original.target_id,
            target_label=original.target_label,
            sentence=words.sentence,
            detail=words.detail,
            changes=changes,
            # The slots that it left now, or the lines it opened, for undoing this step again.
            facts=reopened if taken_out is None else taken_out.replaced.as_facts(),
            undoes_event_id=event_id,
        ),
    )


def _thing(session: Session, step: UndoStep) -> Wording | None:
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


def _left_slots_text(session: Session, taken_out: TakenOut) -> Wording | None:
    """A spool that is used up again leaves the printer in the same step."""
    left = [
        (
            session.get_one(Spool, spool_id),
            out_of_slot(SlotKind(rows[-1].slot_kind), rows[-1].channel),
        )
        for spool_id, rows in taken_out.left_slots.items()
        if rows
    ]

    if len(taken_out.left_slots) == 1:
        return f"Taken {left[0][1]}." if left else None

    return joined([t"{spool_item(spool)} taken {slot}." for spool, slot in left])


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
