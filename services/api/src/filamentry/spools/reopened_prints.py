"""Confirmed prints that ask for a second spool, because the start of a spool moved into them.

Black A was in slot 1 since 09:00, and a print from 10:00 to 11:00 is confirmed on it. When Black A
only went in at 10:30, the print used what was there before as well: Black C, or an unknown spool.
Its grams stay, and it gets an open line for that one (D4, '"Since when" corrected to a later
moment').

A line only opens for a spool that no saved form had grams for beside the charged one
(``forms_shown``). "Don't know yet" is no answer, so such a line stays open, or opens again.
That goes for every change of the slot, and for its undo and putting it back.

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
from filamentry.spools.forms_shown import (
    CHANGE_FACT,
    answers_about,
    has_form,
    note_opened,
    opened_when_booked_again,
    take_opened_after,
    taken_back_at,
    was_answered,
)
from filamentry.spools.models import AttemptUsage, SlotInterval
from filamentry.spools.open_uses import names_its_spool
from filamentry.spools.print_contracts import PrintUse
from filamentry.spools.print_rows import (
    PrintRows,
    certainly_there_from,
    load_prints,
    stretch_of,
)
from filamentry.spools.print_spools import overlaps
from filamentry.spools.reservation_rows import lock_runs
from filamentry.spools.settlements import as_usage, settle_now
from filamentry.spools.undone_slots import (
    SlotsBefore,
    ids_of_confirmed_since,
    prints_joined_by,
)

_OPENED_FACT = "opened_lines"
_CLOSED_FACT = "closed_lines"
_KEPT_OPEN_FACT = "kept_open_lines"
# In the entry of an undo.
_OPENED_BY_UNDO_FACT = "lines_opened_by_undo"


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
    found = [] if entry is None else _lines_in(entry.facts, _OPENED_FACT, _KEPT_OPEN_FACT)

    # An undo that made the row count again can have opened more.
    for step in history.undone_slot_changes(session, current.spool_id):
        found += _opened_by_undo(step.facts).get(current.id, [])

    found += [OpenLine.from_fact(one) for one in opened_when_booked_again(session, current.id)]

    return list(dict.fromkeys(found))


def with_open_lines(
    session: Session, attempt: AttemptUsage, lines: Sequence[UsageLine]
) -> tuple[UsageLine, ...]:
    """These lines, with the open ones that belong beside them by what the slots say now.

    For lines from before or after a move of the grams, that count again: the start of a spool in
    the slot can have been corrected in the meantime.
    """
    charged = {line.spool_id for line in lines if line.spool_id is not None}
    ended_at = attempt.effective_at
    assert ended_at is not None  # noqa: S101 - set at the first settlement
    start = attempt.started_at or attempt.first_seen_at or ended_at
    rows = session.scalars(
        select(SlotInterval)
        .where(
            SlotInterval.printer_id == attempt.printer_id,
            SlotInterval.spool_id.is_not(None),
            SlotInterval.voided_at.is_(None),
            or_(
                SlotInterval.spool_id.in_(charged),
                and_(
                    SlotInterval.loaded_from < ended_at,
                    or_(SlotInterval.loaded_until.is_(None), SlotInterval.loaded_until > start),
                ),
            ),
        )
        .order_by(SlotInterval.loaded_from, SlotInterval.id)
    ).all()
    found = list(lines)

    for row in rows:
        for line in lines_opened_by(session, row):
            # The other lines belong beside the spool of the row, its own one to the print.
            belongs = row.spool_id in charged or line.spool_id == row.spool_id

            if belongs and line.attempt_id == attempt.attempt_id and not line.is_said_in(found):
                found.append(_as_usage(line))

    return tuple(found)


def take_back_reopening(
    session: Session, change_id: UUID, facts: Mapping[str, Any], *, is_undo: bool
) -> None:
    """An undo of the change, or putting it back. A line that got its grams meanwhile stays.
    ``change_id``: the entry of the change itself."""
    if not is_undo:
        for stored in take_opened_after(session, change_id):
            line = OpenLine.from_fact(stored)
            assert line.spool_id is not None  # noqa: S101 - an undo only lets a spool join
            _book(session, line.spool_id, close=(line,), open_=())

    for row_id, lines in _opened_by_undo(facts).items():
        spool_id = session.get_one(SlotInterval, row_id).spool_id
        assert spool_id is not None  # noqa: S101 - only a spool has another one beside it
        _book(session, spool_id, close=lines, open_=())

    opened, closed = _lines_in(facts, _OPENED_FACT), _lines_in(facts, _CLOSED_FACT)

    if not opened and not closed:
        return

    # Only another start of a spool opens or closes lines.
    beside = session.get_one(SlotInterval, UUID(facts["interval_id"])).spool_id
    assert beside is not None  # noqa: S101 - see above

    joined_in = _joined_in((*opened, *closed), beside)

    if is_undo:
        _book(session, beside, close=opened, open_=closed, joined_in=joined_in)
    else:
        _book(session, beside, close=closed, open_=opened, joined_in=joined_in)


def slots_before(session: Session, facts: Mapping[str, Any]) -> SlotsBefore:
    """Call it before the undo of this change, for ``open_after_undo``."""
    return SlotsBefore(_rows_of(session, facts))


def open_after_undo(
    session: Session, facts: Mapping[str, Any], before: SlotsBefore | None
) -> dict[str, Any]:
    """After the undo of a slot change, or putting it back: a print can have been confirmed while
    another answer counted, so without a spool that the slot has again. Returns the facts for the
    entry of the undo. ``facts``: of the change. ``before`` None: it was put back."""
    opened: list[dict[str, Any]] = []
    prints: set[UUID] = set()
    confirmed = [] if before is None else ids_of_confirmed_since(session, facts)

    for row in _rows_of(session, facts):
        if row.voided_at is not None or row.spool_id is None:
            continue

        during = _confirmed_during(session, row.printer_id, (row.loaded_from,))
        booked = _open_unasked(session, row, row.spool_id, during)
        opened += _facts_of_row(booked, row)
        prints |= booked.booked_in

        if before is not None:
            joining = prints_joined_by(session, row, before, confirmed)
            booked = _open_joined(session, row, row.spool_id, joining)
            opened += _facts_of_row(booked, row)
            prints |= booked.booked_in

    if not opened:
        return {}

    return {
        _OPENED_BY_UNDO_FACT: opened,
        PRINTS_WITH_OTHER_LINES_FACT: [str(one) for one in sorted(prints)],
    }


def open_in_print(session: Session, attempt_id: UUID, number: int) -> bool:
    """The same for one print that is booked again as settlement ``number``: a slot can have changed
    while it was taken back. True when its lines changed."""
    attempt = session.get_one(AttemptUsage, attempt_id)

    if attempt.printer_id is None:
        return False

    booked = [as_usage(line) for line in active_lines(session, attempt_id)]
    since = taken_back_at(session, attempt_id, number, booked)
    opened, is_changed = _open_at_starts(session, attempt_id, attempt.printer_id)

    if since is not None:
        joined, has_joined = _open_after_undos(session, attempt_id, attempt.printer_id, since)
        opened += joined
        is_changed = is_changed or has_joined

    if opened:
        note_opened(session, attempt_id, number, opened)

    return is_changed


def _open_at_starts(
    session: Session, attempt_id: UUID, printer_id: UUID
) -> tuple[list[dict[str, Any]], bool]:
    """The lines beside a spool that went in during the print, and whether a line was booked.
    Nothing opens when nobody knows what the form of the print showed."""
    if not has_form(session, attempt_id):
        return [], False

    rows = session.scalars(
        select(SlotInterval)
        .where(
            SlotInterval.printer_id == printer_id,
            SlotInterval.spool_id.is_not(None),
            SlotInterval.voided_at.is_(None),
        )
        .order_by(SlotInterval.loaded_from, SlotInterval.id)
    ).all()
    opened: list[dict[str, Any]] = []
    is_changed = False

    for row in rows:
        assert row.spool_id is not None  # noqa: S101 - by the query

        if attempt_id in _confirmed_during(session, printer_id, (row.loaded_from,)):
            booked = _open_unasked(session, row, row.spool_id, [attempt_id])
            opened += _facts_of_row(booked, row)
            is_changed = is_changed or bool(booked.booked_in)

    return opened, is_changed


def _open_after_undos(
    session: Session, attempt_id: UUID, printer_id: UUID, since: datetime
) -> tuple[list[dict[str, Any]], bool]:
    """The spools that joined because a slot change was undone while the print was taken back, so
    after ``since``. The undo itself found nothing booked to open a line in."""
    opened: list[dict[str, Any]] = []
    is_changed = False

    for change in history.slot_changes_undone_since(session, printer_id, since):
        rows = _rows_of(session, change.facts)
        before = SlotsBefore.of_undone(rows, change.facts)

        for row in rows:
            if row.voided_at is not None or row.spool_id is None:
                continue

            joining = prints_joined_by(session, row, before, [attempt_id])
            booked = _open_joined(session, row, row.spool_id, joining)
            opened += [{**one, CHANGE_FACT: str(change.id)} for one in _facts_of_row(booked, row)]
            is_changed = is_changed or bool(booked.booked_in)

    return opened, is_changed


def _open_unasked(
    session: Session, row: SlotInterval, spool_id: UUID, attempt_ids: Collection[UUID]
) -> ReopenedPrints:
    """``spool_id``: that of the row."""
    slot = (row.slot_kind, row.channel)
    lines = [
        line
        for line in _beside_in(_in_slot(session, attempt_ids, slot), spool_id, slot)
        if not _was_asked_about(session, line, slot, spool_id)
    ]

    return _book(session, spool_id, close=(), open_=lines)


def _open_joined(
    session: Session, row: SlotInterval, spool_id: UUID, attempt_ids: Collection[UUID]
) -> ReopenedPrints:
    """The spool of this row joined these prints by an undo. Who chose the spool that they are
    confirmed on makes no difference. The line is about the row's own spool, so another start of it
    can take the line away again (``PrintsAtStart``)."""
    slot = (row.slot_kind, row.channel)
    lines = [
        OpenLine(attempt_id, spool_id, row.channel)
        for attempt_id in attempt_ids
        if not was_answered(session, attempt_id, slot, spool_id, beside=None)
    ]
    booked = _book(session, None, close=(), open_=lines)
    waiting = [
        line
        for line in lines
        if line not in booked.opened and _is_only_moved_to(session, line.attempt_id, spool_id)
    ]

    return replace(booked, opened=(*booked.opened, *waiting))


def _is_only_moved_to(session: Session, attempt_id: UUID, spool_id: UUID) -> bool:
    """Whether the print has a line for this spool because its grams were moved there (H33.7). That
    is no answer about the spool: its open line comes when the move is undone."""
    answers = answers_about(session, attempt_id, spool_id)
    has_grams = any(
        line.spool_id == spool_id and line.grams is not None
        for line in active_lines(session, attempt_id)
    )

    return True not in answers and (has_grams or not answers)


def _facts_of_row(booked: ReopenedPrints, row: SlotInterval) -> list[dict[str, Any]]:
    return [{**line.as_fact(), "interval_id": str(row.id)} for line in booked.opened]


def starts_that_count(session: Session, facts: Mapping[str, Any]) -> list[datetime]:
    """Since when the contents are in the slots that this change, or its undo, brought back."""
    replaced = {UUID(one) for one in facts["voided_intervals"]}

    return [
        row.loaded_from
        for row in _rows_of(session, facts)
        if row.id in replaced and row.voided_at is None
    ]


def lock_reopened(session: Session, facts: Mapping[str, Any]) -> None:
    """The prints of an undo, before any slot or spool."""
    lines = _lines_in(facts, _OPENED_FACT, _CLOSED_FACT, _OPENED_BY_UNDO_FACT)
    prints = {line.attempt_id for line in lines}

    for row in _rows_of(session, facts):
        prints |= set(_confirmed_during(session, row.printer_id, (row.loaded_from,)))

    prints |= set(ids_of_confirmed_since(session, facts))

    _lock(session, sorted(prints))


def _rows_of(session: Session, facts: Mapping[str, Any]) -> Sequence[SlotInterval]:
    """The rows that a slot change added, ended or replaced."""
    added = [] if facts["interval_id"] is None else [facts["interval_id"]]
    row_ids = {UUID(one) for one in (*added, *facts["voided_intervals"], *facts["ended_intervals"])}

    return session.scalars(
        select(SlotInterval)
        .where(SlotInterval.id.in_(row_ids))
        .order_by(SlotInterval.loaded_from, SlotInterval.id)
    ).all()


def _opened_by_undo(facts: Mapping[str, Any]) -> dict[UUID, list[OpenLine]]:
    """Per row of a slot, the lines that belong beside its spool since an undo."""
    found: dict[UUID, list[OpenLine]] = {}

    for stored in facts.get(_OPENED_BY_UNDO_FACT, []):
        found.setdefault(UUID(stored["interval_id"]), []).append(OpenLine.from_fact(stored))

    return found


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
    """

    def __init__(self, session: Session, current: SlotInterval, since: datetime) -> None:
        assert current.spool_id is not None  # noqa: S101 - by the caller
        self._session = session
        self._spool_id = current.spool_id
        self._slot = (current.slot_kind, current.channel)
        self._attempt_ids = _confirmed_during(
            session, current.printer_id, (current.loaded_from, since)
        )

    def follow(self, open_so_far: Sequence[OpenLine], *, since_unknown: bool) -> ReopenedPrints:
        """Opens and closes lines as the slot says now. ``open_so_far``: those of the old start,
        also those of its own spool, which joined by an undo.

        "I don't know" since when takes no spool out of a print, so every open line stays.
        """
        if since_unknown:
            return ReopenedPrints(kept=tuple(open_so_far))

        self._session.flush()
        with_line = {line.attempt_id for line in open_so_far}
        now = _in_slot(self._session, {*self._attempt_ids, *with_line}, self._slot)
        kept = [line for line in open_so_far if self._is_beside(line, now)]
        closed = [line for line in open_so_far if line not in kept]
        opened = [
            line
            for line in _beside_in(now, self._spool_id, self._slot)
            if line not in kept and not self._was_asked_about(line)
        ]

        booked = _book(
            self._session,
            self._spool_id,
            close=closed,
            open_=opened,
            joined_in=_joined_in(open_so_far, self._spool_id),
        )

        return replace(booked, kept=tuple(kept))

    def _was_asked_about(self, line: OpenLine) -> bool:
        return _was_asked_about(self._session, line, self._slot, self._spool_id)

    def _is_beside(self, line: OpenLine, in_slot: Mapping[UUID, set[UUID | None]]) -> bool:
        """Whether the print used both the spool of the slot and the one of this line."""
        contents = in_slot.get(line.attempt_id, set())

        return self._spool_id in contents and line.spool_id in contents


def _in_slot(
    session: Session, attempt_ids: Collection[UUID], slot: tuple[str, int | None]
) -> dict[UUID, set[UUID | None]]:
    """Per print that used this slot, the spools that were in it. None: an unknown one."""
    rows = load_prints(session, [AttemptUsage.attempt_id.in_(attempt_ids)])
    found: dict[UUID, set[UUID | None]] = {}

    for attempt_id, attempt in rows.attempts.items():
        filaments = rows.filaments_of(attempt)
        named_in_slot = _named_in_slot(rows, attempt, [use for use, _ in filaments], slot)

        for use, of_use in filaments:
            if (use.slot_kind, use.channel) != slot or use.chosen_spool_id is not None:
                continue

            contents = found.setdefault(attempt_id, set())
            contents |= {spool.spool_id for spool in of_use.spools}
            contents |= named_in_slot

            if of_use.has_gap and not names_its_spool(attempt, use):
                contents.add(None)

    return found


def _named_in_slot(
    rows: PrintRows, attempt: AttemptUsage, uses: Sequence[PrintUse], slot: tuple[str, int | None]
) -> set[UUID]:
    """The spools that the owner named for a print logged by hand, and that went in this slot during
    it. They are told apart from the slot (``logged_uses``)."""
    named = {use.chosen_spool_id for use in uses}
    stretch = stretch_of(attempt)

    if stretch.looked_from is None:
        return set()

    return {
        row.spool_id
        for row in rows.slots_of(attempt)
        if row.spool_id is not None
        and row.spool_id in named
        and (row.slot_kind, row.channel) == slot
        and overlaps(row, stretch.looked_from, stretch.ended_by)
    }


def _beside_in(
    in_slot: Mapping[UUID, set[UUID | None]], spool_id: UUID, slot: tuple[str, int | None]
) -> list[OpenLine]:
    """A line for everything that was in the slot beside this spool, per print. A print without
    this spool stays as it is, or asks where its grams belong."""
    return [
        OpenLine(attempt_id, other_id, slot[1])
        for attempt_id, contents in in_slot.items()
        if spool_id in contents
        for other_id in sorted(contents - {spool_id}, key=str)
    ]


def _was_asked_about(
    session: Session, line: OpenLine, slot: tuple[str, int | None], beside: UUID
) -> bool:
    """Whether the owner had their say: a form that they saved had grams for it."""
    return was_answered(session, line.attempt_id, slot, line.spool_id, beside=beside)


# --- Booking --------------------------------------------------------------------------------------


def _joined_in(lines: Iterable[OpenLine], spool_id: UUID) -> frozenset[UUID]:
    """The prints in which this spool has an open line because it joined by an undo."""
    return frozenset(line.attempt_id for line in lines if line.spool_id == spool_id)


def _book(
    session: Session,
    beside: UUID | None,
    *,
    close: Sequence[OpenLine],
    open_: Sequence[OpenLine],
    joined_in: Collection[UUID] = (),
) -> ReopenedPrints:
    """Of prints that are charged to ``beside``; returns what was really opened and closed there.
    None: whatever they are charged to. An open line of ``beside`` itself in the prints of
    ``joined_in`` charges nothing to it, and is opened and closed whatever else they have.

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
        wanted_open = [line for line in open_ if line.attempt_id == attempt_id]
        wanted_close = [line for line in close if line.attempt_id == attempt_id]
        is_charged = beside is None or any(
            line.spool_id == beside and (line.grams is not None or attempt_id not in joined_in)
            for line in lines
        )

        if not is_charged:
            opened += [line for line in wanted_open if line.spool_id != beside]
            closed += [line for line in wanted_close if line.spool_id != beside]
            wanted_open = [line for line in wanted_open if line.spool_id == beside]
            wanted_close = [line for line in wanted_close if line.spool_id == beside]

        to_close = {(line.spool_id, line.channel): line for line in wanted_close}
        kept = [
            line
            for line in lines
            if line.grams is not None
            or line.after_weigh_in_g is not None
            or (line.spool_id, line.channel) not in to_close
        ]
        to_open = [line for line in wanted_open if not line.is_said_in(kept)]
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
