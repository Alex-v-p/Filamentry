"""Confirmed prints of the printer, when a change of a slot that they used is undone.

Black C was in slot 1 until Black A, since 17:30, and a print from 18:01 is confirmed on Black A.
Without that change Black C was there for the whole print. It joins the print: an open line for it,
and the grams stay where they are (D4, "a change of a slot it used is undone").

What the slots said right before the undo decides, not what they said when the print was confirmed:
a question that the owner left as it was isn't asked again by the undo of something else. So the
line is booked at the undo, because the slots alone can't tell it afterwards. A print logged by hand
goes by what the owner knew when naming its spool (``logged_uses``), and needs no line for this. A
spool that went in during the print joins by itself, and so does an unknown one (``open_uses``).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.spools.contracts import SlotKind
from filamentry.spools.models import AttemptUsage, SlotInterval
from filamentry.spools.print_rows import PrintRows, load_prints, stretch_of
from filamentry.spools.print_spools import overlaps


@dataclass(frozen=True)
class _Said:
    """What a row of a slot said."""

    slot: tuple[UUID, str, int | None]
    spool_id: UUID | None
    since: datetime
    until: datetime | None

    @classmethod
    def by(cls, row: SlotInterval) -> _Said:
        return cls(slot_of(row), row.spool_id, row.loaded_from, row.loaded_until)


class SlotsBefore:
    """``rows``: those of the change, as they are before its undo."""

    def __init__(self, rows: Sequence[SlotInterval]) -> None:
        self._said = [_Said.by(row) for row in rows if row.voided_at is None]

    @classmethod
    def of_undone(cls, rows: Sequence[SlotInterval], facts: Mapping[str, Any]) -> SlotsBefore:
        """What they said while this change counted, when it is undone by now. ``facts``: of the
        change."""
        before = cls(())
        ended = facts["ended_intervals"]

        for row in rows:
            if str(row.id) == facts["interval_id"]:
                before._said.append(_Said.by(row))
            elif str(row.id) in ended:
                until = datetime.fromisoformat(ended[str(row.id)]["ended_at"])
                before._said.append(replace(_Said.by(row), until=until))

        return before

    def is_longer_now(self, row: SlotInterval, start: datetime, end: datetime | None) -> bool:
        """Whether this spool was in the slot at a moment of the print at which it wasn't before
        the undo."""
        began = max(row.loaded_from, start)
        until = min((one for one in (row.loaded_until, end) if one is not None), default=None)

        return not any(
            (said.slot, said.spool_id) == (slot_of(row), row.spool_id)
            and said.since <= began
            and (said.until is None or (until is not None and until <= said.until))
            for said in self._said
        )


def slot_of(row: SlotInterval) -> tuple[UUID, str, int | None]:
    return row.printer_id, row.slot_kind, row.channel


def ids_of_confirmed_since(session: Session, facts: Mapping[str, Any]) -> list[UUID]:
    """The confirmed prints that the undo of this change can give another spool: those that ended
    after the earliest moment that it is about."""
    row_ids = [UUID(one) for one in (*facts["voided_intervals"], *facts["ended_intervals"])]
    since = [
        datetime.fromisoformat(ended["ended_at"]) for ended in facts["ended_intervals"].values()
    ]
    voided = set(facts["voided_intervals"])
    rows = session.scalars(select(SlotInterval).where(SlotInterval.id.in_(row_ids))).all()
    since += [row.loaded_from for row in rows if str(row.id) in voided]

    if not rows:
        return []

    return list(
        session.scalars(
            select(AttemptUsage.attempt_id)
            .where(
                AttemptUsage.printer_id == rows[0].printer_id,
                AttemptUsage.settlement_number > 0,
                AttemptUsage.is_voided.is_(False),
                AttemptUsage.is_removed.is_(False),
                AttemptUsage.effective_at > min(since),
            )
            .order_by(AttemptUsage.attempt_id)
        )
    )


def prints_joined_by(
    session: Session, row: SlotInterval, before: SlotsBefore, attempt_ids: Sequence[UUID]
) -> list[UUID]:
    """The prints of the printer that used this slot, and in which its spool was from the start and
    for longer than was said before the undo."""
    if row.slot_kind == SlotKind.UNKNOWN or not attempt_ids:
        return []

    rows = load_prints(session, [AttemptUsage.attempt_id.in_(attempt_ids)])

    return [
        attempt_id
        for attempt_id, attempt in rows.attempts.items()
        if _joins(rows, attempt, row, before)
    ]


def _joins(rows: PrintRows, attempt: AttemptUsage, row: SlotInterval, before: SlotsBefore) -> bool:
    stretch = stretch_of(attempt)
    start, end = stretch.looked_from, stretch.ended_by
    uses = rows.uses_of(attempt)

    if start is None or attempt.uses is None or not overlaps(row, start, end):
        return False

    used_slot = any((use.slot_kind, use.channel) == (row.slot_kind, row.channel) for use in uses)
    is_by_hand = any(use.known_when_named is not None for use in uses)
    joins_by_itself = row.loaded_from > start

    return (
        used_slot
        and not is_by_hand
        and not joins_by_itself
        and before.is_longer_now(row, start, end)
    )
