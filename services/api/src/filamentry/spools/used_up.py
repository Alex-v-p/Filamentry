"""Taking spools out of use, bringing them back and deleting them for good."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, fields
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.spools import history, history_text, slots
from filamentry.spools.administration import CannotBeUsedUp, SpoolDescription, UsedUpObstacle
from filamentry.spools.books import SpoolBook, load_book, load_books
from filamentry.spools.catalogue import save_with_unique_label
from filamentry.spools.contracts import SlotKind
from filamentry.spools.free_filament_order import judge
from filamentry.spools.free_filament_types import HeldAs
from filamentry.spools.history_format import out_of_slot
from filamentry.spools.inputs import grams_change
from filamentry.spools.models import (
    LedgerEntry,
    ReservationRow,
    SettlementLine,
    SlotColour,
    SlotInterval,
    Spool,
    Tare,
    WeighIn,
)
from filamentry.spools.slot_history import ReplacedIntervals
from filamentry.spools.stock import lock_spools, mark_stock_changed

_REFUSALS = {
    UsedUpObstacle.OPEN_RESERVATIONS: (
        "{spool} still has filament reserved. Move those prints to another spool or confirm their"
        " usage first."
    ),
    UsedUpObstacle.PRINT_RUNNING: "{print} is using {spool} now.",
    UsedUpObstacle.PRINT_NOT_CONFIRMED: "Confirm {print} first. It used {spool}.",
    UsedUpObstacle.GRAMS_UNKNOWN: (
        "How much {print} used of {spool} is unknown. Weigh the spool, or enter the grams first."
    ),
}


# --- Whether it can -------------------------------------------------------------------------------


def used_up_obstacles(session: Session, spool_ids: Collection[UUID]) -> list[CannotBeUsedUp]:
    """Why these spools can't be marked as used up. A spool that can is not in the list."""
    found = [_obstacle(book) for book in load_books(session, spool_ids).values()]

    return [obstacle for obstacle in found if obstacle is not None]


def _obstacle(book: SpoolBook) -> CannotBeUsedUp | None:
    """The first that applies. A print that only may have used the spool doesn't stop it."""
    spool_id = book.spool.id

    if any(hold.held_as is HeldAs.RESERVATION for hold in book.free.holds):
        return CannotBeUsedUp(spool_id, UsedUpObstacle.OPEN_RESERVATIONS)

    found: dict[UsedUpObstacle, CannotBeUsedUp] = {}

    for on_spool in book.facts.prints:
        judged = judge(on_spool, book.facts.anchor)

        if not on_spool.is_certain or judged.is_settled:
            continue

        if judged.grams_unknown:
            obstacle = UsedUpObstacle.GRAMS_UNKNOWN
        elif on_spool.ended_by is None:
            obstacle = UsedUpObstacle.PRINT_RUNNING
        else:
            obstacle = UsedUpObstacle.PRINT_NOT_CONFIRMED

        found.setdefault(
            obstacle, CannotBeUsedUp(spool_id, obstacle, on_spool.print_id, on_spool.label)
        )

    return next((found[obstacle] for obstacle in UsedUpObstacle if obstacle in found), None)


# --- Used up, and in use again --------------------------------------------------------------------


def retire_spool(
    session: Session, actor: Actor, spool_id: UUID, *, demo_now: datetime | None = None
) -> None:
    """Takes a spool out of use, and out of its slot. Its history and code stay."""
    retire_spools(session, actor, [spool_id], demo_now=demo_now)


def retire_spools(
    session: Session,
    actor: Actor,
    spool_ids: Sequence[UUID],
    *,
    demo_now: datetime | None = None,
) -> None:
    """Marks all of these as used up, or none. They leave their slots; history and codes stay.

    One history entry for all of them. Refused with the code of the first obstacle
    (``UsedUpObstacle``), and every spool that can't in the context. ``demo_now`` is the clock of
    the recorded demo, for the slots of sample spools.
    """
    slots.lock_slots(session)
    locked = lock_spools(session, spool_ids)
    retiring = [
        locked[spool_id]
        for spool_id in dict.fromkeys(spool_ids)
        if locked[spool_id].retired_at is None
    ]

    if not retiring:
        return

    taken_out = take_out_of_use(session, retiring, demo_now)
    _record_used_up(session, actor, retiring, taken_out.left_slots, taken_out.replaced)


@dataclass(frozen=True)
class TakenOut:
    """Which slots each spool left, and what an undo needs to put it back."""

    left_slots: dict[UUID, Sequence[SlotInterval]]
    replaced: ReplacedIntervals


def take_out_of_use(
    session: Session, spools: Sequence[Spool], demo_now: datetime | None
) -> TakenOut:
    """Refuses, or marks all of these as used up and empties their slots. Writes no history.

    Also for an undo that has the same effect. Requires the locks on the slots and the spools.
    """
    _refuse_obstacles(session, {spool.id: spool for spool in spools})
    now = utc_now()
    taken_out = TakenOut({}, ReplacedIntervals())

    for spool in spools:
        left_at = demo_now if spool.simulated and demo_now is not None else now
        taken_out.left_slots[spool.id] = slots.unload_spool(
            session, spool.id, left_at, taken_out.replaced
        )
        spool.retired_at = now

    mark_stock_changed(session, [spool.id for spool in spools])

    return taken_out


def _refuse_obstacles(session: Session, spools: dict[UUID, Spool]) -> None:
    obstacles = used_up_obstacles(session, spools)

    if not obstacles:
        return

    first = obstacles[0]
    message = _REFUSALS[first.obstacle].format(
        spool=spools[first.spool_id].label, print=first.print_label or "A print"
    )

    raise ConflictError(
        message,
        code=first.obstacle.value,
        context={
            "spools": [
                {
                    "spool_id": str(one.spool_id),
                    "label": spools[one.spool_id].label,
                    "reason": one.obstacle.value,
                    "print_label": one.print_label,
                }
                for one in obstacles
            ]
        },
    )


def _record_used_up(
    session: Session,
    actor: Actor,
    spools: Sequence[Spool],
    left_slots: dict[UUID, Sequence[SlotInterval]],
    replaced: ReplacedIntervals,
) -> None:
    books = load_books(session, [spool.id for spool in spools])
    left_g = {spool.id: books[spool.id].free.net_g for spool in spools}

    if len(spools) == 1:
        [spool] = spools
        out_of = [
            out_of_slot(SlotKind(slot.slot_kind), slot.channel) for slot in left_slots[spool.id]
        ]
        words = history_text.spool_used_up(
            actor, spool, left_g[spool.id], out_of[-1] if out_of else None
        )
    else:
        words = history_text.spools_used_up(actor, spools, left_g)

    values = [history.in_use(spool.id) for spool in spools]
    emptied = [
        value
        for spool_id, rows in left_slots.items()
        if rows
        for value in (
            *(
                history.slot_content(row.printer_id, SlotKind(row.slot_kind), row.channel)
                for row in rows
            ),
            history.place(spool_id),
        )
    ]
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="spool.retired",
            target_type="spool",
            target_id=spools[0].id,
            target_label=spools[0].label,
            sentence=words.sentence,
            detail=words.detail,
            items=words.items,
            changes={"retired": change(False, True)},
            facts={"spool_ids": [str(spool.id) for spool in spools], **replaced.as_facts()},
            # Not the slot: when that holds another spool by then, the undo leaves it alone.
            undo=history.while_unchanged(*values),
            ends_undo=history.changed(*values, *emptied),
        ),
    )


def restore_spool(
    session: Session, actor: Actor, spool_id: UUID, new_label: str | None = None
) -> None:
    """Brings a used up spool back, not in a slot. ``new_label`` for when its name is taken."""
    spool = lock_spools(session, [spool_id])[spool_id]

    if spool.retired_at is None:
        return

    old_label = spool.label
    spool.retired_at = None

    if new_label is not None:
        spool.label = new_label.strip()

        if not spool.label:
            raise InvalidInputError("A spool needs a label.")

    save_with_unique_label(session, spool)
    mark_stock_changed(session, [spool_id])
    net_g = load_book(session, spool_id).free.net_g
    words = history_text.spool_in_use_again(actor, spool, net_g, old_label)
    in_use = history.in_use(spool.id)
    label = history.described(spool.id, "label")
    changes = {"retired": change(True, False)}
    ends_undo = history.changed(in_use)

    if spool.label != old_label:
        changes["label"] = change(old_label, spool.label)
        ends_undo |= history.changed(label)

    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="spool.restored",
            target_type="spool",
            target_id=spool.id,
            target_label=spool.label,
            sentence=words.sentence,
            detail=words.detail,
            items=words.items,
            changes=changes,
            facts={"spool_ids": [str(spool.id)]},
            undo=history.while_unchanged(in_use, *([label] if "label" in changes else [])),
            ends_undo=ends_undo,
        ),
    )


# --- For good -------------------------------------------------------------------------------------


def delete_spool(session: Session, actor: Actor, spool_id: UUID) -> None:
    """Deletes a used up spool that no print ever used. Its code is never given out again."""
    slots.lock_slots(session)
    spool = lock_spools(session, [spool_id])[spool_id]

    if spool.retired_at is None:
        raise ConflictError("Mark it as used up first.", code="spool_in_use")

    book = load_book(session, spool_id)

    if _was_used(session, book):
        raise ConflictError(
            f"A print used {spool.label}, so it stays in the history.", code="spool_was_used"
        )

    words = history_text.spool_deleted(actor, spool, book.free.net_g)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="spool.deleted",
            target_type="spool",
            target_id=spool.id,
            target_label=spool.label,
            sentence=words.sentence,
            detail=words.detail,
            items=words.items,
            changes={"net_g": grams_change(book.free.net_g, None)},
            ends_undo=history.changed(*_values_of(session, spool_id)),
        ),
    )

    for table in (LedgerEntry, WeighIn, Tare, SlotInterval, SlotColour, ReservationRow):
        session.execute(delete(table).where(table.spool_id == spool_id))

    session.delete(spool)
    session.flush()


def can_be_deleted(session: Session, spool_id: UUID) -> bool:
    """A used up spool that no print ever used."""
    book = load_book(session, spool_id)

    return book.spool.retired_at is not None and not _was_used(session, book)


def _was_used(session: Session, book: SpoolBook) -> bool:
    """Also usage that was corrected or taken back: the history of that print names the spool."""
    used = select(SettlementLine.id).where(SettlementLine.spool_id == book.spool.id).limit(1)

    return session.scalar(used) is not None or any(one.is_certain for one in book.facts.prints)


def _values_of(session: Session, spool_id: UUID) -> list[str]:
    """Everything that an undo of an older entry could need of this spool."""
    was_in = session.scalars(
        select(SlotInterval).where(
            SlotInterval.spool_id == spool_id, SlotInterval.slot_kind != SlotKind.UNKNOWN
        )
    )

    return [
        history.exists(spool_id),
        history.anchor(spool_id),
        history.empty_weight(spool_id),
        history.in_use(spool_id),
        history.place(spool_id),
        *(history.described(spool_id, field.name) for field in fields(SpoolDescription)),
        # Undoing the change that took it out would put it back.
        *{
            history.slot_content(row.printer_id, SlotKind(row.slot_kind), row.channel)
            for row in was_in
        },
    ]


def mark_labels_printed(session: Session, spool_ids: Collection[UUID]) -> None:
    """The print window with these labels opened. Writes no history (D9 has no entry for it)."""
    now = utc_now()

    for spool in lock_spools(session, spool_ids).values():
        spool.label_printed_at = now

    session.flush()
