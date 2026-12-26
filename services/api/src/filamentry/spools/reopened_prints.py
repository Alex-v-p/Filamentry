"""Confirmed prints that ask for a second spool, because the start of a spool moved into them.

Black A was in slot 1 since 09:00, and a print from 10:00 to 11:00 is confirmed on it. When Black A
only went in at 10:30, the print used what was there before as well: Black C, or an unknown spool.
Its grams stay, and it gets an open line for that one (D4, '"Since when" corrected to a later
moment').

The line is booked, because the slots alone can't tell it afterwards: they look the same when the
owner answered "Leave it", or left the spool out of the form.

The grams of the print can be on Black C by then, moved with H33.7. Nothing is booked in that case,
but the entry of the slot change has the line all the same: it opens when that move is undone.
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
from filamentry.spools.models import AttemptUsage, SettlementRow, SlotInterval
from filamentry.spools.print_rows import certainly_there_from, load_prints, stretch_of, uses_of
from filamentry.spools.print_spools import certain_spools
from filamentry.spools.reservation_rows import lock_runs
from filamentry.spools.settlements import as_usage, settle_now
from filamentry.spools.slot_starts import was_replaced_at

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
    reason.

    ``opened`` and ``closed`` also have the lines of prints that aren't charged to the spool of the
    slot now. ``booked_in`` are the prints of which the lines really changed.
    """

    opened: tuple[OpenLine, ...] = ()
    closed: tuple[OpenLine, ...] = ()
    kept: tuple[OpenLine, ...] = ()
    booked_in: frozenset[UUID] = frozenset()

    @property
    def opened_in(self) -> set[UUID]:
        return {line.attempt_id for line in self.opened if line.attempt_id in self.booked_in}

    @property
    def attempt_ids(self) -> list[UUID]:
        """The prints of which an undo of this can change the lines."""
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
    """The lines that belong beside the spool of this row, because of the start that it gives."""
    if current.spool_id is None:
        return []

    entry = history.entry_of_slot_content(session, current.spool_id, current.id)

    return [] if entry is None else _lines_in(entry.facts, _OPENED_FACT, _KEPT_OPEN_FACT)


def with_open_lines(
    session: Session, attempt: AttemptUsage, lines: Sequence[UsageLine]
) -> tuple[UsageLine, ...]:
    """These lines, with the open ones that belong beside them by what the slots say now.

    For lines from before or after a move of the grams, that count again: the start of a spool in
    the slot can have been corrected in the meantime.
    """
    charged = {line.spool_id for line in lines if line.spool_id is not None}
    rows = session.scalars(
        select(SlotInterval)
        .where(
            SlotInterval.printer_id == attempt.printer_id,
            SlotInterval.spool_id.in_(charged),
            SlotInterval.voided_at.is_(None),
        )
        .order_by(SlotInterval.loaded_from, SlotInterval.id)
    ).all()
    found = list(lines)

    for row in rows:
        for line in lines_opened_by(session, row):
            if line.attempt_id == attempt.attempt_id and not line.is_said_in(found):
                found.append(_as_usage(line))

    return tuple(found)


def take_back_reopening(session: Session, facts: Mapping[str, Any], *, is_undo: bool) -> None:
    """An undo of the change, or putting it back. A line that got its grams meanwhile stays."""
    opened, closed = _lines_in(facts, _OPENED_FACT), _lines_in(facts, _CLOSED_FACT)

    if not opened and not closed:
        return

    # Only another start of a spool opens or closes lines.
    beside = session.get_one(SlotInterval, UUID(facts["interval_id"])).spool_id
    assert beside is not None  # noqa: S101 - see above

    if is_undo:
        _book(session, beside, close=opened, open_=closed)
    else:
        _book(session, beside, close=closed, open_=opened)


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
    old or the new start lies in them, or because they have an open line of an earlier change.
    Prints are locked before slots and spools."""
    current = session.scalar(
        select(SlotInterval).where(
            SlotInterval.printer_id == change.printer_id,
            SlotInterval.slot_kind == change.slot_kind,
            SlotInterval.channel.is_not_distinct_from(change.channel),
            SlotInterval.spool_id == change.spool_id,
            SlotInterval.voided_at.is_(None),
            SlotInterval.loaded_until.is_(None),
        )
    )

    # Any other content opens no line here.
    if current is not None:
        during = _confirmed_during(session, change.printer_id, (current.loaded_from, since))
        with_line = [line.attempt_id for line in lines_opened_by(session, current)]
        _lock(session, sorted({*during, *with_line}))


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
    ``last_known`` is ``current``, or the row with the start that was told before "I don't know".
    """

    def __init__(
        self, session: Session, current: SlotInterval, last_known: SlotInterval, since: datetime
    ) -> None:
        self._session = session
        self._spool_id = current.spool_id
        self._slot = (current.slot_kind, current.channel)
        self._attempt_ids = _confirmed_during(
            session, current.printer_id, (current.loaded_from, since)
        )
        self._before = self._in_slot()
        self._last_known = last_known
        # The slot doesn't show it any more, but with that start these prints had both spools.
        self._had_both_before = (
            set()
            if last_known is current
            else set(_confirmed_during(session, current.printer_id, (last_known.loaded_from,)))
        )

    def follow(self, open_so_far: Sequence[OpenLine], *, since_unknown: bool) -> ReopenedPrints:
        """Opens and closes lines as the slot says now. ``open_so_far``: those of the old start.

        "I don't know" since when takes no spool out of a print, so every open line stays.
        """
        if since_unknown:
            return ReopenedPrints(kept=tuple(open_so_far))

        self._session.flush()
        now = self._in_slot()
        kept = [line for line in open_so_far if self._is_beside(line, now)]
        closed = [line for line in open_so_far if line not in kept]
        opened = []

        for attempt_id, contents in now.items():
            # A print from before the new start stays as it is, or asks where its grams belong.
            if self._spool_id not in contents:
                continue

            for spool_id in sorted(contents - {self._spool_id}, key=str):
                line = OpenLine(attempt_id, spool_id, self._slot[1])

                if line not in kept and not self._was_asked_about(line):
                    opened.append(line)

        assert self._spool_id is not None  # noqa: S101 - by the caller
        booked = _book(self._session, self._spool_id, close=closed, open_=opened)

        return replace(booked, kept=tuple(kept))

    def _was_asked_about(self, line: OpenLine) -> bool:
        """Whether the form of the print had both spools, so that the owner had their say."""
        had_both = line.attempt_id in self._had_both_before or self._is_beside(line, self._before)

        return had_both and self._was_confirmed_with_last_known(line.attempt_id)

    def _was_confirmed_with_last_known(self, attempt_id: UUID) -> bool:
        """False when the print was only confirmed while another answer counted, such as "I don't
        know": its form didn't have both spools."""
        confirmed_at = _confirmed_at(self._session, attempt_id)

        return not all(was_replaced_at(self._session, self._last_known, confirmed_at))

    def _is_beside(self, line: OpenLine, in_slot: Mapping[UUID, set[UUID | None]]) -> bool:
        """Whether the print used both the spool of the slot and the one of this line."""
        contents = in_slot.get(line.attempt_id, set())

        return self._spool_id in contents and line.spool_id in contents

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


def _confirmed_at(session: Session, attempt_id: UUID) -> list[datetime]:
    """When the owner confirmed the usage that counts now, and corrected it."""
    settlements = session.scalars(
        select(SettlementRow)
        .where(SettlementRow.attempt_id == attempt_id)
        .order_by(SettlementRow.number)
    ).all()
    since_void: list[SettlementRow] = []

    for one in settlements:
        since_void = [] if one.void_reason is not None else [*since_void, one]

    # Later ones without an entry were booked by a slot change or an undo, not by the owner.
    return [
        one.created_at
        for one in since_void
        if one is since_void[0]
        or history.entry_of_settlement(session, attempt_id, one.number) is not None
    ]


# --- Booking --------------------------------------------------------------------------------------


def _book(
    session: Session, beside: UUID, *, close: Sequence[OpenLine], open_: Sequence[OpenLine]
) -> ReopenedPrints:
    """Of prints that are charged to ``beside``; returns what was really opened and closed there.

    A print that isn't charged to it, because its grams moved to another spool, stays as it is. Its
    lines are returned as they were given, for when that move is undone.
    """
    opened: list[OpenLine] = []
    closed: list[OpenLine] = []
    booked_in: set[UUID] = set()

    for attempt_id in sorted({line.attempt_id for line in (*close, *open_)}):
        attempt = lock_attempt(session, attempt_id)

        if not attempt.is_settled:
            continue

        lines = [as_usage(line) for line in active_lines(session, attempt_id)]

        if all(line.spool_id != beside for line in lines):
            opened += [line for line in open_ if line.attempt_id == attempt_id]
            closed += [line for line in close if line.attempt_id == attempt_id]
            continue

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
        booked_in.add(attempt_id)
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

    return ReopenedPrints(
        opened=tuple(opened), closed=tuple(closed), booked_in=frozenset(booked_in)
    )


def _as_usage(line: OpenLine) -> UsageLine:
    return UsageLine(line.spool_id, line.channel, None, Provenance.MANUAL)
