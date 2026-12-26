"""The history entries of slot changes, and what an undo needs to take one back."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import NO_UNDO, ActivityEvent, Actor, LinkedItem, Wording
from filamentry.activity.sentences import change as value_change
from filamentry.spools import history
from filamentry.spools.contracts import SlotChange, SlotKind
from filamentry.spools.history_format import spool_item
from filamentry.spools.history_slot_text import SlotContent, SlotMove
from filamentry.spools.models import SlotInterval, Spool

# The rows of the slots that the spool of the entry left: empty since then.
EMPTIED_INTERVALS_FACT = "emptied_intervals"
# The row that says that the spool was in another slot until this change.
CAME_FROM_FACT = "came_from_interval"


@dataclass(frozen=True)
class EndedInterval:
    until: datetime | None  # what the row said before
    ended_at: datetime


@dataclass
class ReplacedIntervals:
    """The rows that a change ended or voided, as they were, and those it added.

    ``added`` is the content of the slot itself, ``emptied`` the rows of the slots
    that its spool left.
    """

    ended: dict[UUID, EndedInterval] = field(default_factory=dict)
    voided: list[UUID] = field(default_factory=list)
    added: UUID | None = None
    emptied: list[UUID] = field(default_factory=list)
    came_from: UUID | None = None

    def end(self, rows: Sequence[SlotInterval], since: datetime, now: datetime) -> None:
        """Ends these rows at ``since``. One that began then or later is voided."""
        for row in rows:
            if row.loaded_from >= since:
                row.voided_at = now
                self.voided.append(row.id)
            else:
                self.ended[row.id] = EndedInterval(row.loaded_until, since)
                row.loaded_until = since

    def void(self, rows: Sequence[SlotInterval], now: datetime) -> None:
        for row in rows:
            row.voided_at = now
            self.voided.append(row.id)

    def stay_until(self, row: SlotInterval, until: datetime) -> None:
        """Lets a row that ended last longer, when it turns out to have ended later."""
        if row.loaded_until is not None and row.loaded_until < until:
            self.ended[row.id] = EndedInterval(row.loaded_until, until)
            row.loaded_until = until
            row.came_back = False

    def start_later(
        self, row: SlotInterval, before: SlotInterval | None, until: datetime, now: datetime
    ) -> None:
        """Voids a row whose content went in later than was said. What was in the slot before it
        stayed until then."""
        row.voided_at = now
        self.voided.append(row.id)

        if before is not None and before.loaded_until is not None and before.loaded_until < until:
            self.ended[before.id] = EndedInterval(before.loaded_until, until)

    def as_facts(self) -> dict[str, Any]:
        return {
            "interval_id": None if self.added is None else str(self.added),
            CAME_FROM_FACT: None if self.came_from is None else str(self.came_from),
            EMPTIED_INTERVALS_FACT: [str(row_id) for row_id in self.emptied],
            "voided_intervals": [str(row_id) for row_id in self.voided],
            "ended_intervals": {
                str(row_id): {
                    "until": None if one.until is None else one.until.isoformat(),
                    "ended_at": one.ended_at.isoformat(),
                }
                for row_id, one in self.ended.items()
            },
        }


def spools_in(session: Session, rows: Sequence[SlotInterval]) -> dict[UUID, Spool]:
    wanted = {row.spool_id for row in rows if row.spool_id is not None}

    return {spool.id: spool for spool in session.scalars(select(Spool).where(Spool.id.in_(wanted)))}


def content_of(row: SlotInterval | None, spools: Mapping[UUID, Spool]) -> SlotContent:
    if row is None:
        return SlotContent(known=False)

    spool = None if row.spool_id is None else spools[row.spool_id]

    return SlotContent(
        known=True, spool=spool, since=row.loaded_from, since_unknown=row.since_unknown
    )


def running_print(change: SlotChange) -> tuple[LinkedItem, ...]:
    return () if change.running_print is None else (change.running_print,)


def with_others(
    items: tuple[LinkedItem, ...], spools: Mapping[UUID, Spool]
) -> tuple[LinkedItem, ...]:
    """Also the spools that were recorded here for a time that now belongs to another one."""
    named = {item.id for item in items}

    return (*items, *(spool_item(spool) for spool in spools.values() if spool.id not in named))


def record_change(
    session: Session,
    actor: Actor,
    action: str,
    change: SlotChange,
    move: SlotMove,
    *,
    sentence: Wording,
    detail: Wording | None,
    items: tuple[LinkedItem, ...],
    moved: Sequence[Spool],
    replaced: ReplacedIntervals,
    left: Sequence[SlotInterval] = (),
    facts: Mapping[str, Any] | None = None,
    also_needs: Sequence[str] = (),
    changed_prints: Sequence[UUID] = (),
    demo_at: datetime | None = None,
) -> None:
    """``moved``: the spools that are in another place now. ``left``: what was recorded for the
    spool in other slots, or the slot that it left. ``also_needs``: values that only the undo
    depends on. ``changed_prints``: those that got another open line, so that an older entry about
    their grams can't be undone any more. ``replaced`` is for the undo. ``demo_at``: an entry of the
    sample data, from that moment and without undo."""
    before, after = move.before.spool, move.after.spool
    slot = history.slot_content(change.printer_id, change.slot_kind, change.channel)
    left_slots = [
        history.slot_content(row.printer_id, SlotKind(row.slot_kind), row.channel) for row in left
    ]
    places = [history.place(spool.id) for spool in moved]

    # Several spools can be in an unknown slot, so only the place of the spool itself counts there.
    values = [*left_slots, *places]
    if change.slot_kind is not SlotKind.UNKNOWN:
        values.append(slot)

    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="printer",
            target_id=change.printer_id,
            sentence=sentence,
            detail=detail,
            items=items,
            changes={
                "spool_id": value_change(before and str(before.id), after and str(after.id)),
                "since": value_change(
                    move.before.since and move.before.since.isoformat(), move.since.isoformat()
                ),
            },
            facts={
                **replaced.as_facts(),
                "slot_kind": change.slot_kind.value,
                "channel": change.channel,
                **(facts or {}),
            },
            undo=NO_UNDO if demo_at else history.while_unchanged(*values, *also_needs),
            ends_undo=history.changed(*values, *map(history.usage, changed_prints)),
            occurred_at=demo_at,
            sample=demo_at is not None,
        ),
    )
