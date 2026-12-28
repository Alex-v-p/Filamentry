"""Confirmed prints that another spool joins, when what the slots said about them changes.

Black C was in slot 1 until Black A, since 17:30, and a print from 18:01 is confirmed on Black A.
Without that change Black C was there for the whole print. It joins the print: an open line for it,
and the grams stay where they are (D4, "a change of a slot it used is undone").

What the slots said right before the undo decides, not what they said when the print was confirmed:
a question that the owner left as it was isn't asked again by the undo of something else. So the
line is booked at the undo, because the slots alone can't tell it afterwards. A print logged by hand
goes by what the owner knew when naming its spool (``logged_uses``), and needs no line for this. A
spool that went in during the print joins by itself, and so does an unknown one (``open_uses``).

A print that was merged is compared in the same way when the merge is undone, with what the slots
said before the merge. Then it makes no difference whether a change in between was entered,
corrected or undone, and a print logged by hand needs a line for it too: nothing else tells it from
a change that has the question of H33.7 (D4, "A slot was changed while a print was merged").
"""

from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.spools.contracts import SlotKind
from filamentry.spools.history import SlotStep
from filamentry.spools.logged_uses import Filament, spools_of_logged
from filamentry.spools.models import AttemptUsage, SlotInterval
from filamentry.spools.print_rows import (
    PrintRows,
    load_prints,
    stretch_of,
    uses_of,
)
from filamentry.spools.print_spools import overlaps
from filamentry.spools.slot_history import EMPTIED_INTERVALS_FACT


@dataclass(frozen=True)
class _Said:
    """What a row of a slot said."""

    slot: tuple[UUID, str, int | None]
    spool_id: UUID | None
    since: datetime
    until: datetime | None
    start_given: str | None

    @classmethod
    def by(cls, row: SlotInterval) -> _Said:
        return cls(slot_of(row), row.spool_id, row.loaded_from, row.loaded_until, row.start_given)


class SlotsBefore:
    """What the slots said before something changed them."""

    def __init__(self, said: Iterable[_Said]) -> None:
        self._said = tuple(said)

    @classmethod
    def of_rows(cls, rows: Sequence[SlotInterval]) -> SlotsBefore:
        """``rows``: those of a change, as they are before its undo."""
        return cls(_Said.by(row) for row in rows if row.voided_at is None)

    def rows_of(self, printer_id: UUID | None) -> list[SlotInterval]:
        """The old slot facts, as input for the same rule used on the current rows."""
        return [
            SlotInterval(
                printer_id=said.slot[0],
                slot_kind=said.slot[1],
                channel=said.slot[2],
                spool_id=said.spool_id,
                loaded_from=said.since,
                loaded_until=said.until,
                start_given=said.start_given,
            )
            for said in self._said
            if said.slot[0] == printer_id
        ]

    def is_longer_now(self, row: SlotInterval, start: datetime, end: datetime | None) -> bool:
        """Whether this spool was in the slot at a moment of the print at which it wasn't then."""
        began = max(row.loaded_from, start)
        until = min((one for one in (row.loaded_until, end) if one is not None), default=None)

        return not any(
            (said.slot, said.spool_id) == (slot_of(row), row.spool_id)
            and said.since <= began
            and (said.until is None or (until is not None and until <= said.until))
            for said in self._said
        )


def back_through(
    rows: Sequence[SlotInterval], steps: Iterable[SlotStep]
) -> Iterator[tuple[SlotStep, SlotsBefore]]:
    """Each step with what the slots said right before it. ``rows``: all of them as they are now,
    also the voided ones. ``steps``: newest first, without a gap."""
    said = {str(row.id): _Said.by(row) for row in rows}
    counting = {str(row.id) for row in rows if row.voided_at is None}

    for step in steps:
        facts = step.change.facts
        added = {facts["interval_id"], *facts.get(EMPTIED_INTERVALS_FACT, [])}
        voided = set(facts["voided_intervals"])

        # An undo took away what the change added, and gave back what it had voided.
        came, went = (voided, added) if step.is_undo else (added, voided)
        counting = (counting - came) | went

        for row_id, ended in facts["ended_intervals"].items():
            until = ended["ended_at"] if step.is_undo else ended["until"]

            if row_id in said:
                said[row_id] = replace(
                    said[row_id], until=None if until is None else datetime.fromisoformat(until)
                )

        yield step, SlotsBefore(one for row_id, one in said.items() if row_id in counting)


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
    if not attempt_ids:
        return []

    rows = load_prints(session, [AttemptUsage.attempt_id.in_(attempt_ids)])

    return [
        attempt_id
        for attempt_id, attempt in rows.attempts.items()
        if joins(rows, attempt, row, before)
    ]


def joins(rows: PrintRows, attempt: AttemptUsage, row: SlotInterval, before: SlotsBefore) -> bool:
    """Whether the spool of this row joins the print, by what was said ``before``."""
    stretch = stretch_of(attempt)
    start, end = stretch.looked_from, stretch.ended_by

    if (
        start is None
        or attempt.uses is None
        or row.slot_kind == SlotKind.UNKNOWN
        or not overlaps(row, start, end)
        or not before.is_longer_now(row, start, end)
    ):
        return False

    if any(use.known_when_named is not None for use in uses_of(attempt)):
        return _is_news_by_hand(rows, attempt, row)

    used_slot = any(
        (use.slot_kind, use.channel) == (row.slot_kind, row.channel)
        for use in rows.uses_of(attempt)
    )
    joins_by_itself = row.loaded_from > start

    return used_slot and not joins_by_itself


def _is_news_by_hand(rows: PrintRows, attempt: AttemptUsage, row: SlotInterval) -> bool:
    """Of a print logged by hand. ``logged_uses`` says which spools it has beside the named ones,
    and those with ``joined_during`` are in it without a line."""
    named = _named_by_lines(rows, attempt)
    filaments = _filaments_by_lines(rows, attempt, named)

    return row.spool_id not in named and any(
        spool.spool_id == row.spool_id and not spool.joined_during
        for use, of_use in filaments
        if (use.slot_kind, use.channel) == (row.slot_kind, row.channel)
        for spool in of_use.spools
    )


def _named_by_lines(rows: PrintRows, attempt: AttemptUsage) -> set[UUID | None]:
    return {
        line.spool_id
        for line in rows.lines.get(attempt.attempt_id, [])
        if line.spool_id is not None or line.grams != 0
    }


def _filaments_by_lines(
    rows: PrintRows, attempt: AttemptUsage, named: Collection[UUID | None]
) -> list[Filament]:
    """Of a print logged by hand. The lines name its spools: a print that is booked again is only
    told with them afterwards."""
    first_use = uses_of(attempt)[0]

    return spools_of_logged(
        [replace(first_use, chosen_spool_id=spool_id) for spool_id in sorted(named, key=str)],
        stretch_of(attempt),
        rows.slots_of(attempt),
        rows.stock_for(attempt),
    )
