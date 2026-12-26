"""Confirmed prints that ask for a second spool, because the start of a spool moved into them.

Black A was in slot 1 since 09:00, and a print from 10:00 to 11:00 is confirmed on it. When Black A
only went in at 10:30, the print used what was there before as well: Black C, or an unknown spool.
Its grams stay, and it gets an open line for that one (D4, '"Since when" corrected to a later
moment').

The line is booked, because the slots alone can't tell it afterwards: they look the same when the
owner answered "Leave it", or left the spool out of the form.
"""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.spools import history
from filamentry.spools.attempts import active_lines, lock_attempt
from filamentry.spools.contracts import (
    PRINTS_WITH_OTHER_LINES_FACT,
    AttemptTimes,
    Settlement,
    SlotChange,
    UsageLine,
)
from filamentry.spools.models import AttemptUsage, SlotInterval
from filamentry.spools.print_rows import certainly_there_from, load_prints, stretch_of, uses_of
from filamentry.spools.print_spools import certain_spools
from filamentry.spools.reservation_rows import lock_runs
from filamentry.spools.settlements import as_usage, settle_now

_OPENED_FACT = "opened_lines"
_CLOSED_FACT = "closed_lines"
_KEPT_OPEN_FACT = "kept_open_lines"


@dataclass(frozen=True)
class OpenLine:
    """A line without grams. ``spool_id`` None: "Unknown spool"."""

    attempt_id: UUID
    spool_id: UUID | None
    channel: int | None

    def is_said_in(self, lines: Iterable[UsageLine]) -> bool:
        """Whether one of these lines is about this spool already."""
        if self.spool_id is not None:
            return any(line.spool_id == self.spool_id for line in lines)

        return any(line.spool_id is None and line.channel in (None, self.channel) for line in lines)

    def as_fact(self) -> dict[str, Any]:
        return {
            "attempt_id": str(self.attempt_id),
            "spool_id": None if self.spool_id is None else str(self.spool_id),
            "channel": self.channel,
        }

    @classmethod
    def from_fact(cls, stored: Mapping[str, Any]) -> OpenLine:
        spool_id = stored["spool_id"]

        return cls(
            UUID(stored["attempt_id"]),
            None if spool_id is None else UUID(spool_id),
            stored["channel"],
        )


@dataclass(frozen=True)
class ReopenedPrints:
    """What one change did. ``kept``: lines of an earlier change that are still open for the same
    reason."""

    opened: tuple[OpenLine, ...] = ()
    closed: tuple[OpenLine, ...] = ()
    kept: tuple[OpenLine, ...] = ()

    @property
    def opened_in(self) -> set[UUID]:
        return {line.attempt_id for line in self.opened}

    @property
    def attempt_ids(self) -> list[UUID]:
        """The prints of which the lines changed."""
        return sorted({line.attempt_id for line in (*self.opened, *self.closed)})

    def as_facts(self) -> dict[str, Any]:
        return {
            _OPENED_FACT: [line.as_fact() for line in self.opened],
            _CLOSED_FACT: [line.as_fact() for line in self.closed],
            _KEPT_OPEN_FACT: [line.as_fact() for line in self.kept],
            PRINTS_WITH_OTHER_LINES_FACT: [str(one) for one in self.attempt_ids],
        }


NOTHING_REOPENED = ReopenedPrints()


def lines_opened_by(session: Session, current: SlotInterval) -> list[OpenLine]:
    """The lines that are open because of the start that this row gives."""
    if current.spool_id is None:
        return []

    entry = history.entry_of_slot_content(session, current.spool_id, current.id)

    return [] if entry is None else _lines_in(entry.facts, _OPENED_FACT, _KEPT_OPEN_FACT)


def take_back_reopening(session: Session, facts: Mapping[str, Any], *, is_undo: bool) -> None:
    """An undo of the change, or putting it back. A line that got its grams meanwhile stays."""
    opened, closed = _lines_in(facts, _OPENED_FACT), _lines_in(facts, _CLOSED_FACT)

    if is_undo:
        _book(session, close=opened, open_=closed)
    else:
        _book(session, close=closed, open_=opened)


def lock_reopened(session: Session, facts: Mapping[str, Any]) -> None:
    """The prints of an undo, before any slot or spool."""
    lines = _lines_in(facts, _OPENED_FACT, _CLOSED_FACT)
    _lock(session, sorted({line.attempt_id for line in lines}))


def _lines_in(facts: Mapping[str, Any], *names: str) -> list[OpenLine]:
    # Other entries, and those from before this existed, don't have these facts.
    return [OpenLine.from_fact(stored) for name in names for stored in facts.get(name, [])]


# --- Which prints ---------------------------------------------------------------------------------


def lock_prints_during(session: Session, change: SlotChange, since: datetime) -> None:
    """The confirmed prints that a new start for what is in the slot can open or close, because the
    old or the new start lies in them. Prints are locked before slots and spools."""
    start = session.scalar(
        select(SlotInterval.loaded_from).where(
            SlotInterval.printer_id == change.printer_id,
            SlotInterval.slot_kind == change.slot_kind,
            SlotInterval.channel.is_not_distinct_from(change.channel),
            SlotInterval.spool_id == change.spool_id,
            SlotInterval.voided_at.is_(None),
            SlotInterval.loaded_until.is_(None),
        )
    )

    # Any other content opens no line here.
    if start is not None:
        _lock(session, _confirmed_during(session, change.printer_id, (start, since)))


def _confirmed_during(
    session: Session, printer_id: UUID, moments: Collection[datetime]
) -> Sequence[UUID]:
    return session.scalars(
        select(AttemptUsage.attempt_id)
        .where(
            AttemptUsage.printer_id == printer_id,
            AttemptUsage.settlement_number > 0,
            AttemptUsage.is_voided.is_(False),
            AttemptUsage.is_removed.is_(False),
            or_(
                *(
                    and_(certainly_there_from() < moment, AttemptUsage.effective_at > moment)
                    for moment in moments
                )
            ),
        )
        .order_by(AttemptUsage.attempt_id)
    ).all()


def _lock(session: Session, attempt_ids: Iterable[UUID]) -> None:
    attempts = [lock_attempt(session, attempt_id) for attempt_id in attempt_ids]
    runs = [one.planned_run_id for one in attempts if one.planned_run_id is not None]

    if runs:
        lock_runs(session, runs)


class PrintsAtStart:
    """The confirmed prints in which the old or the new start of a spool lies.

    Make it before the slot changes, and call ``follow`` after it. Requires ``lock_prints_during``.
    """

    def __init__(self, session: Session, current: SlotInterval, since: datetime) -> None:
        self._session = session
        self._spool_id = current.spool_id
        self._slot = (current.slot_kind, current.channel)
        self._attempt_ids = _confirmed_during(
            session, current.printer_id, (current.loaded_from, since)
        )
        self._before = self._in_slot()

    def follow(self, open_so_far: Sequence[OpenLine]) -> ReopenedPrints:
        """Opens and closes lines as the slot says now. ``open_so_far``: those of the old start."""
        self._session.flush()
        now = self._in_slot()
        kept = [line for line in open_so_far if self._is_beside(line, now)]
        closed = [line for line in open_so_far if line not in kept]
        opened = []

        for attempt_id, contents in now.items():
            if not self._is_charged(attempt_id):
                continue

            for spool_id in sorted(contents - {self._spool_id}, key=str):
                line = OpenLine(attempt_id, spool_id, self._slot[1])

                # With both there before, the form asked about them, so the owner had their say.
                if line not in kept and not self._is_beside(line, self._before):
                    opened.append(line)

        booked = _book(self._session, close=closed, open_=opened)

        return replace(booked, kept=tuple(kept))

    def _is_beside(self, line: OpenLine, in_slot: Mapping[UUID, set[UUID | None]]) -> bool:
        """Whether the print used both the spool of the slot and the one of this line."""
        contents = in_slot.get(line.attempt_id, set())

        return self._spool_id in contents and line.spool_id in contents

    def _is_charged(self, attempt_id: UUID) -> bool:
        return any(
            line.spool_id == self._spool_id for line in active_lines(self._session, attempt_id)
        )

    def _in_slot(self) -> dict[UUID, set[UUID | None]]:
        """Per print that used this slot, the spools that were in it. None: an unknown one."""
        rows = load_prints(self._session, [AttemptUsage.attempt_id.in_(self._attempt_ids)])
        found: dict[UUID, set[UUID | None]] = {}

        for attempt_id, attempt in rows.attempts.items():
            for use in uses_of(attempt):
                if (use.slot_kind, use.channel) != self._slot or use.chosen_spool_id is not None:
                    continue

                of_use = certain_spools(
                    use, stretch_of(attempt), rows.slots_of(attempt), rows.stock_for(attempt)
                )
                contents = found.setdefault(attempt_id, set())
                contents |= {spool.spool_id for spool in of_use.spools}

                if of_use.has_gap:
                    contents.add(None)

        return found


# --- Booking --------------------------------------------------------------------------------------


def _book(
    session: Session, *, close: Sequence[OpenLine], open_: Sequence[OpenLine]
) -> ReopenedPrints:
    """Returns what was really opened and closed. The other lines stay as they are booked."""
    opened: list[OpenLine] = []
    closed: list[OpenLine] = []

    for attempt_id in sorted({line.attempt_id for line in (*close, *open_)}):
        attempt = lock_attempt(session, attempt_id)

        if not attempt.is_settled:
            continue

        lines = [as_usage(line) for line in active_lines(session, attempt_id)]
        to_close = {
            (line.spool_id, line.channel): line for line in close if line.attempt_id == attempt_id
        }
        kept = [
            line
            for line in lines
            if line.grams is not None
            or line.after_weigh_in_g is not None
            or (line.spool_id, line.channel) not in to_close
        ]
        to_open = [
            line for line in open_ if line.attempt_id == attempt_id and not line.is_said_in(kept)
        ]
        booked = [*kept, *(_as_usage(line) for line in to_open)]

        if not booked or set(booked) == set(lines):
            continue

        opened += to_open
        closed += [to_close[line.spool_id, line.channel] for line in lines if line not in kept]
        settle_now(
            session,
            # Not recorded: the entry of the slot change says who.
            OWNER,
            Settlement(
                attempt_id=attempt_id,
                planned_run_id=None,
                times=AttemptTimes(attempt.started_at, attempt.ended_after, attempt.effective_at),
                lines=tuple(booked),
                request_key="",
                corrects=attempt.settlement_number,
                simulated=attempt.simulated,
                record_event=False,
            ),
        )

    return ReopenedPrints(opened=tuple(opened), closed=tuple(closed))


def _as_usage(line: OpenLine) -> UsageLine:
    return UsageLine(line.spool_id, line.channel, None, Provenance.MANUAL)
