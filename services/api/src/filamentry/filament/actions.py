"""Filament thrown away or added, marking spools as used up, bringing one back, and undo."""

from collections.abc import Collection, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEntry, ActivityFilter, Actor
from filamentry.filament.reading import (
    FilamentNow,
    demo_age_clock,
    place_in_history,
    plan_of_spool,
    plans_of_spools,
    spool_refs,
)
from filamentry.filament.schemas_actions import (
    AdjustedSpool,
    AmountPreview,
    BackInSlot,
    DeletedSpool,
    UndoneAmount,
    UndoResult,
    UseAgainResult,
    UsedUpResult,
    UsedUpSpool,
)
from filamentry.filament.schemas_amounts import SpoolRefOut
from filamentry.filament.trial import leaving_nothing
from filamentry.printer import service as printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import PRINTS_WITH_OTHER_LINES_FACT
from filamentry.spools.free_filament_types import FreeFilament
from filamentry.spools.history_contracts import UndoOutcome
from filamentry.spools.schemas import AdjustmentRequest, AmountOut, SpoolView

# --- Thrown away and added ------------------------------------------------------------------------


def adjust_spool(
    session: Session, actor: Actor, spool_id: UUID, request: AdjustmentRequest
) -> AdjustedSpool:
    stock = spools.get_spool(session, spool_id).stock
    new = request.to_adjustment(place_at=place_in_history(session, stock))
    entry_id = spools.adjust_spool(session, actor, spool_id, new)
    spool = SpoolView.of(spools.get_spool(session, spool_id))

    return AdjustedSpool(
        **spool.model_dump(), event_id=_entry_of_change(session, spool_id, entry_id)
    )


def _entry_of_change(session: Session, spool_id: UUID, ledger_entry_id: UUID) -> UUID:
    entries, _ = activity.list_events(
        session, ActivityFilter(item_ids=(spool_id,), actions=("ledger.adjusted",)), limit=10
    )

    return next(
        one.id for one in entries if one.facts.get("ledger_entry_id") == str(ledger_entry_id)
    )


def preview_adjustment(
    session: Session, spool_id: UUID, request: AdjustmentRequest
) -> AmountPreview:
    """What adding or throwing away would leave. It is the save itself, taken back."""
    age_clock = demo_age_clock(session, printer.reported_slots(session))

    def free() -> FreeFilament:
        return spools.free_filament(session, [spool_id], demo_now=age_clock)[spool_id]

    spools.get_spool(session, spool_id)
    before = free()

    with leaving_nothing(session):
        adjust_spool(session, OWNER, spool_id, request)
        after = free()
        of_plan = plan_of_spool(session, spool_id)

    return AmountPreview(before=AmountOut.of(before), after=AmountOut.of(after), plan=of_plan)


def delete_spool(session: Session, actor: Actor, spool_id: UUID) -> DeletedSpool:
    """For good: only a used up spool that no print used."""
    spools.delete_spool(session, actor, spool_id)

    return DeletedSpool(spool_id=spool_id)


# --- Used up, and in use again --------------------------------------------------------------------


def mark_used_up(session: Session, actor: Actor, spool_ids: Collection[UUID]) -> UsedUpResult:
    """All of them, or none. Refused with the reason of the first that can't (409)."""
    now = FilamentNow(session, only=list(dict.fromkeys(spool_ids)))
    was_in_use = {one.stock.spool_id for one in now.in_use}
    spools.retire_spools(session, actor, list(spool_ids), demo_now=printer.demo_moment(session))
    event_id = None

    if was_in_use:
        [entry], _ = activity.list_events(
            session, ActivityFilter(actions=("spool.retired",)), limit=1
        )
        event_id = entry.id

    return UsedUpResult(
        event_id=event_id,
        spools=[
            UsedUpSpool(
                spool=now.ref(spool_id),
                net_g=now.free[spool_id].net_g,
                left=now.place_of(spool_id) if spool_id in was_in_use else None,
            )
            for spool_id in now.details
        ],
    )


def use_again(
    session: Session, actor: Actor, spool_id: UUID, new_label: str | None
) -> UseAgainResult:
    """Back with its last grams, not in a slot. 409 ``label_in_use`` when its name is taken."""
    spools.restore_spool(session, actor, spool_id, new_label)
    session.flush()
    stock = spools.get_spool(session, spool_id).stock

    return UseAgainResult(spool=SpoolRefOut.of(stock), net_g=stock.net_g)


# --- Undo -----------------------------------------------------------------------------------------


def preview_undo(session: Session, event_ids: Sequence[UUID]) -> UndoResult:
    """What undoing these would do, or the refusal. Stores nothing."""
    with leaving_nothing(session):
        result = undo(session, OWNER, event_ids)

    return result.model_copy(update={"event_ids": []})


def undo(session: Session, actor: Actor, event_ids: Sequence[UUID]) -> UndoResult:
    """Undoes these entries, all or none. Undoing an undo puts it back.

    A weighing that was saved with a print takes the print back too, whichever of its two entries
    is given.
    """
    entries = [activity.get_event(session, event_id) for event_id in dict.fromkeys(event_ids)]
    # Prints before slots and spools: those of moved grams, and those that a slot change opens or
    # closes. Whoever corrects such a print holds it too, before its spools.
    about_prints = {
        one.target_id
        for one in entries
        if one.target_type == "attempt" and one.target_id is not None
    }
    in_slots = {
        print_id for one in entries for print_id in spools.prints_of_slot_undo(session, one.id)
    }
    printer.hold_prints(session, about_prints | in_slots)
    named = {item.id for one in entries for item in one.items if item.kind == "spool"}
    places_before = _Places(session, named)
    demo_now = printer.demo_moment(session)
    outcomes = [_undo_one(session, actor, one, demo_now) for one in entries]
    session.flush()

    return UndoResult(
        event_ids=[one.event_id for one in outcomes if one.event_id is not None],
        amounts=_amounts(session, outcomes),
        back_in_slot=places_before.compared_with(outcomes),
    )


def _undo_one(
    session: Session, actor: Actor, entry: ActivityEntry, demo_now: datetime | None
) -> UndoOutcome:
    outcome = printer.undo_with_print(session, actor, entry.id, demo_now=demo_now)

    if outcome is None:
        outcome = spools.undo(session, actor, entry.id, demo_now=demo_now)

    session.flush()
    _read_prints_again(session, entry, outcome)

    return outcome


def _read_prints_again(session: Session, entry: ActivityEntry, outcome: UndoOutcome) -> None:
    """A slot change that is undone or put back can give confirmed prints a second spool."""
    steps = [] if outcome.event_id is None else [activity.get_event(session, outcome.event_id)]
    steps.append(entry)

    # An undo only names the entry that it takes back, which has the time of the change.
    while entry.undoes_event_id is not None:
        entry = activity.get_event(session, entry.undoes_event_id)
        steps.append(entry)

    moved = [entry.target_id] if entry.target_type == "attempt" and entry.target_id else []
    moved += [
        UUID(print_id)
        for step in steps
        for print_id in step.facts.get(PRINTS_WITH_OTHER_LINES_FACT, [])
    ]
    since = (entry.changes.get("since") or {}).get("to")

    if entry.target_type == "printer" and since is not None:
        # What came back can have been in the slot from before the change: "I don't know" has the
        # moment of saving.
        starts = [datetime.fromisoformat(since)]
        starts += [] if outcome.slots_back_since is None else [outcome.slots_back_since]
        printer.read_open_usage(session, moved, printer_id=entry.target_id, since=min(starts))
    else:
        printer.read_open_usage(session, moved)


def _amounts(session: Session, outcomes: Sequence[UndoOutcome]) -> list[UndoneAmount]:
    """Per spool from before the first entry to after the last."""
    first = {one.spool_id: one for outcome in reversed(outcomes) for one in outcome.amounts}
    last = {one.spool_id: one for outcome in outcomes for one in outcome.amounts}
    refs = spool_refs(session, last)
    plans = plans_of_spools(session, last)

    return [
        UndoneAmount(
            spool=refs[spool_id],
            net_g_before=first[spool_id].net_g_before,
            net_g_after=last[spool_id].net_g_after,
            plan=plans.get(spool_id),
        )
        for spool_id in last
    ]


class _Places:
    """Where these spools were before the undo, to say which slot one leaves."""

    def __init__(self, session: Session, spool_ids: Collection[UUID]) -> None:
        self._now = FilamentNow(session, only=spool_refs(session, spool_ids))

    def compared_with(self, outcomes: Sequence[UndoOutcome]) -> list[BackInSlot]:
        return [
            BackInSlot(
                spool=self._now.ref(spool_id),
                is_back=is_back,
                left=None if is_back else self._now.place_of(spool_id),
            )
            for outcome in outcomes
            for spool_id, is_back in outcome.back_in_slot
        ]
