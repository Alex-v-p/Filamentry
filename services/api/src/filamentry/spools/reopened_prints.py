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
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, case, exists, func, or_, select
from sqlalchemy.orm import Session

from filamentry.spools import history
from filamentry.spools.attempts import active_lines, lock_attempt
from filamentry.spools.contracts import (
    PRINTS_WITH_OTHER_LINES_FACT,
    SlotChange,
    SlotKind,
    UsageLine,
)
from filamentry.spools.forms_shown import (
    CHANGE_FACT,
    answers_about,
    drop_opened_after,
    has_form,
    note_opened,
    opened_after,
    opened_when_booked_again,
    taken_back_at,
    was_answered,
)
from filamentry.spools.models import AttemptUsage, SettlementLine, SlotInterval
from filamentry.spools.open_lines import (
    CLOSED_FACT,
    KEPT_OPEN_FACT,
    NOTHING_REOPENED,
    OPENED_FACT,
    OpenLine,
    ReopenedPrints,
    as_open_usage,
    book_lines,
    joined_prints,
)
from filamentry.spools.open_uses import names_its_spool, open_uses
from filamentry.spools.print_contracts import PrintUse
from filamentry.spools.print_rows import (
    PrintRows,
    certainly_there_from,
    load_prints,
    stretch_of,
)
from filamentry.spools.print_spools import named_since_unknown_after, overlaps
from filamentry.spools.reservation_rows import lock_runs
from filamentry.spools.settlements import as_usage
from filamentry.spools.slot_reading import row_before
from filamentry.spools.slot_starts import last_known_start
from filamentry.spools.undone_slots import (
    SlotsBefore,
    back_through,
    ids_of_confirmed_since,
    joins,
    prints_joined_by,
    slot_of,
    slots_used_by,
)

# In the entry of an undo.
_OPENED_BY_UNDO_FACT = "lines_opened_by_undo"
# The lines of spools that joined while the print was taken back, and that this step closed.
_CLOSED_WITH_CHANGE_FACT = "lines_closed_with_change"


def lines_opened_by(session: Session, current: SlotInterval) -> list[OpenLine]:
    """The lines that belong beside the spool of this row, because of the start that it gives."""
    if current.spool_id is None:
        return []

    entry = history.entry_of_slot_content(session, current.spool_id, current.id)
    found = [] if entry is None else _lines_in(entry.facts, OPENED_FACT, KEPT_OPEN_FACT)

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
    had_a_line = select(SettlementLine.spool_id).where(
        SettlementLine.attempt_id == attempt.attempt_id, SettlementLine.spool_id.is_not(None)
    )
    rows = session.scalars(
        select(SlotInterval)
        .where(
            SlotInterval.printer_id == attempt.printer_id,
            SlotInterval.spool_id.is_not(None),
            SlotInterval.voided_at.is_(None),
            or_(
                SlotInterval.spool_id.in_(charged),
                # Such as one that is in the slot since "I don't know", so after the print by now.
                SlotInterval.spool_id.in_(had_a_line),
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
                found.append(as_open_usage(line))

    return tuple(found)


def take_back_reopening(
    session: Session, change_id: UUID, facts: Mapping[str, Any], *, is_undo: bool
) -> None:
    """An undo of the change, or putting it back. A line that got its grams meanwhile stays.
    ``change_id``: the entry of the change itself."""
    for stored in opened_after(session, change_id):
        line = OpenLine.from_fact(stored)
        assert line.spool_id is not None  # noqa: S101 - only a spool joins in this way
        book_lines(session, line.spool_id, close=(line,), open_=())

    drop_opened_after(session, change_id)

    for row_id, lines in _opened_by_undo(facts).items():
        spool_id = session.get_one(SlotInterval, row_id).spool_id
        assert spool_id is not None  # noqa: S101 - only a spool has another one beside it
        book_lines(session, spool_id, close=lines, open_=())

    opened, closed = _lines_in(facts, OPENED_FACT), _lines_in(facts, CLOSED_FACT)

    if not opened and not closed:
        return

    # Only another start of a spool opens or closes lines.
    beside = session.get_one(SlotInterval, UUID(facts["interval_id"])).spool_id
    assert beside is not None  # noqa: S101 - see above

    joined_in = joined_prints((*opened, *closed), beside)

    if is_undo:
        book_lines(session, beside, close=opened, open_=closed, joined_in=joined_in)
    else:
        book_lines(session, beside, close=closed, open_=opened, joined_in=joined_in)


def slots_before(session: Session, facts: Mapping[str, Any]) -> SlotsBefore:
    """Call it before the undo of this change, for ``open_after_undo``."""
    return SlotsBefore.of_rows(_rows_of(session, facts))


def joined_with(
    session: Session, change_id: UUID, facts: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """The lines of spools that joined a print because of this change, or its undo, while the print
    was taken back. They go with the next step. Call it before that step, for ``open_after_undo``.
    ``facts``: of the change and the step that counts now."""
    put_back = [
        stored
        for stored in facts.get(_OPENED_BY_UNDO_FACT, [])
        if stored.get(CHANGE_FACT) == str(change_id)
    ]

    return [*opened_after(session, change_id), *put_back]


def open_after_undo(
    session: Session,
    facts: Mapping[str, Any],
    before: SlotsBefore | None,
    gone: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """After the undo of a slot change, or putting it back: a print can have been confirmed while
    another answer counted, so without a spool that the slot has again. Returns the facts for the
    entry of the undo. ``facts``: of the change. ``before`` None: it was put back. ``gone``: from
    ``joined_with``."""
    opened: list[dict[str, Any]] = []
    prints = {OpenLine.from_fact(stored).attempt_id for stored in gone}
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

    for row, waiting in _maybe_swapped_by(session, facts):
        # A print that was confirmed while this row didn't count has nothing that comes back.
        if row.voided_at is None and row.spool_id is not None:
            booked = _open_joined(
                session, row, row.spool_id, _without_open_line(session, waiting, row.spool_id)
            )
            opened += _facts_of_row(booked, row)
            prints |= booked.booked_in

    if before is None:
        again, booked_in = _open_with_change(session, facts.get(_CLOSED_WITH_CHANGE_FACT, []))
        opened += again
        prints |= booked_in

    if not opened and not gone:
        return {}

    return {
        _OPENED_BY_UNDO_FACT: opened,
        _CLOSED_WITH_CHANGE_FACT: list(gone),
        PRINTS_WITH_OTHER_LINES_FACT: [str(one) for one in sorted(prints)],
    }


def _maybe_swapped_by(
    session: Session, facts: Mapping[str, Any]
) -> list[tuple[SlotInterval, list[UUID]]]:
    """Of a slot change: its rows with a spool since "I don't know", each with the confirmed prints
    that this spool may have been in (``prints_maybe_swapped``). The same whether the change counts
    at this moment or not, so that these prints can be locked before it does."""
    found = []

    for row in _rows_of(session, facts):
        if row.spool_id is None or not row.since_unknown or row.slot_kind == SlotKind.UNKNOWN:
            continue

        content = _content_before(session, row)

        if content is not None and content.spool_id not in (None, row.spool_id):
            found.append((row, _confirmed_since_known(session, content)))

    return found


def _content_before(session: Session, row: SlotInterval) -> SlotInterval | None:
    """What was in the slot before the spool of this row. When the row doesn't count now, that can
    be there still."""
    before = row_before(session, row) or session.scalar(
        select(SlotInterval).where(
            SlotInterval.printer_id == row.printer_id,
            SlotInterval.slot_kind == row.slot_kind,
            SlotInterval.channel.is_not_distinct_from(row.channel),
            SlotInterval.id != row.id,
            SlotInterval.voided_at.is_(None),
            SlotInterval.loaded_from <= row.loaded_from,
            SlotInterval.loaded_until.is_(None),
        )
    )

    # The same spool with another start.
    if before is not None and before.spool_id == row.spool_id:
        return row_before(session, before)

    return before


def _without_open_line(
    session: Session, attempt_ids: Collection[UUID], spool_id: UUID
) -> list[UUID]:
    return [
        attempt_id
        for attempt_id in attempt_ids
        if not any(
            line.spool_id == spool_id and line.grams is None
            for line in active_lines(session, attempt_id)
        )
    ]


def _open_with_change(
    session: Session, closed: Sequence[dict[str, Any]]
) -> tuple[list[dict[str, Any]], set[UUID]]:
    """The change is put back, so the spools that joined with it are in their prints again. Also
    returns the prints that got a line."""
    opened: list[dict[str, Any]] = []
    prints: set[UUID] = set()

    for stored in closed:
        row = session.get_one(SlotInterval, UUID(stored["interval_id"]))

        if row.voided_at is not None or row.spool_id is None:
            continue

        booked = _open_joined(session, row, row.spool_id, [OpenLine.from_fact(stored).attempt_id])
        opened += [{**one, CHANGE_FACT: stored[CHANGE_FACT]} for one in _facts_of_row(booked, row)]
        prints |= booked.booked_in

    return opened, prints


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
        joined, has_joined = _open_after_changes(session, attempt_id, attempt.printer_id, since)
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


def _open_after_changes(
    session: Session, attempt_id: UUID, printer_id: UUID, since: datetime
) -> tuple[list[dict[str, Any]], bool]:
    """The spools that joined because of what was said about the slots while the print was taken
    back, so after ``since``: a change that was entered, corrected or undone. That found nothing
    booked to open a line in. Only the slots before all of it and those of now are compared."""
    steps = history.slot_steps_since(session, since)

    if not steps:
        return [], False

    slot_rows = session.scalars(
        select(SlotInterval)
        .where(SlotInterval.printer_id == printer_id)
        .order_by(SlotInterval.loaded_from, SlotInterval.id)
    ).all()
    before_steps = list(back_through(slot_rows, steps))
    _, before_all = before_steps[-1]
    rows = load_prints(session, [AttemptUsage.attempt_id == attempt_id])
    attempt = rows.attempts[attempt_id]
    opened: list[dict[str, Any]] = []
    is_changed = False

    for row in slot_rows:
        if (
            row.voided_at is not None
            or row.spool_id is None
            or not joins(rows, attempt, row, before_all)
        ):
            continue

        # The last step that let it join. When that is taken back, the spool goes again.
        step = next(step for step, before in before_steps if joins(rows, attempt, row, before))
        booked = _open_joined(session, row, row.spool_id, [attempt_id])
        opened += [{**one, CHANGE_FACT: str(step.change.id)} for one in _facts_of_row(booked, row)]
        is_changed = is_changed or bool(booked.booked_in)

    # Another spool since nobody knows when, named while the print was taken back.
    named_in = {step.change.facts["interval_id"]: step.change.id for step, _ in before_steps}
    counting = [row for row in slot_rows if row.voided_at is None]

    ended_by = stretch_of(attempt).ended_by

    for slot in slots_used_by(rows, attempt):
        for row in named_since_unknown_after(slot, ended_by, counting):
            if row.spool_id is None or ended_by is None or str(row.id) not in named_in:
                continue

            # Only its start was corrected, so no other spool was named.
            if last_known_start(session, row).loaded_from < ended_by:
                continue

            change_id = named_in[str(row.id)]
            booked = _open_joined(session, row, row.spool_id, [attempt_id])
            opened += [{**one, CHANGE_FACT: str(change_id)} for one in _facts_of_row(booked, row)]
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

    return book_lines(session, spool_id, close=(), open_=lines)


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
    booked = book_lines(session, None, close=(), open_=lines)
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


def spools_since_unknown(session: Session, facts: Mapping[str, Any]) -> set[UUID]:
    """After the undo of this change, or putting it back: the spools of which it only changed the
    start, back to "I don't know". That takes no spool out of a print (``PrintsAtStart.follow``).
    """
    rows = _rows_of(session, facts)
    other_starts = {(slot_of(row), row.spool_id) for row in rows if row.voided_at is not None}

    return {
        row.spool_id
        for row in rows
        if row.spool_id is not None
        and row.voided_at is None
        and row.since_unknown
        and (slot_of(row), row.spool_id) in other_starts
    }


def prints_reopened(session: Session, change_id: UUID, facts: Mapping[str, Any]) -> list[UUID]:
    """The confirmed prints that the undo of this change, or putting it back, can open or close."""
    lines = _lines_in(
        facts, OPENED_FACT, CLOSED_FACT, _OPENED_BY_UNDO_FACT, _CLOSED_WITH_CHANGE_FACT
    )
    lines += [OpenLine.from_fact(stored) for stored in opened_after(session, change_id)]
    prints = {line.attempt_id for line in lines}

    for row in _rows_of(session, facts):
        prints |= set(_confirmed_during(session, row.printer_id, (row.loaded_from,)))

    prints |= set(ids_of_confirmed_since(session, facts))

    for _, maybe_swapped in _maybe_swapped_by(session, facts):
        prints |= set(maybe_swapped)

    return sorted(prints)


def lock_reopened(session: Session, change_id: UUID, facts: Mapping[str, Any]) -> list[UUID]:
    """The prints of an undo, before any slot or spool."""
    prints = prints_reopened(session, change_id, facts)
    lock_prints(session, prints)

    return prints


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


def prints_during(session: Session, change: SlotChange, since: datetime) -> list[UUID]:
    """The confirmed prints that a change of a slot can open or close. ``since``: its moment.

    Those are the prints with an open line that ended after it. A new start for what is in the slot
    can also do it when the old or the new start lies in the print."""
    open_line = exists().where(
        SettlementLine.attempt_id == AttemptUsage.attempt_id,
        SettlementLine.superseded_by_id.is_(None),
        SettlementLine.spool_id.is_not(None),
        SettlementLine.grams.is_(None),
    )
    found = set(
        session.scalars(
            select(AttemptUsage.attempt_id).where(
                AttemptUsage.printer_id == change.printer_id,
                AttemptUsage.settlement_number > 0,
                AttemptUsage.is_voided.is_(False),
                AttemptUsage.is_removed.is_(False),
                AttemptUsage.effective_at > since,
                open_line,
            )
        )
    )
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

    found |= set(prints_maybe_swapped(session, change))

    # Any other content opens no line here.
    if current is not None:
        found |= set(_confirmed_during(session, change.printer_id, (current.loaded_from, since)))
        found |= set(_confirmed_without_start(session, current))
        found |= {line.attempt_id for line in lines_opened_by(session, current)}

    return sorted(found)


def lock_prints_during(session: Session, change: SlotChange, since: datetime) -> list[UUID]:
    """``prints_during``. Prints are locked before slots and spools."""
    prints = prints_during(session, change, since)
    lock_prints(session, prints)

    return prints


def prints_maybe_swapped(session: Session, change: SlotChange) -> list[UUID]:
    """The confirmed prints that a swap may lie in, when another spool is named in the slot with "I
    don't know" since when (D4, "Slots"). The same when that spool was named with a time, and the
    owner takes that time back: it may have been in the prints on what was there before. Ask before
    the slot changes.
    """
    if not change.since_unknown or change.spool_id is None or change.slot_kind is SlotKind.UNKNOWN:
        return []

    current = session.scalar(
        select(SlotInterval).where(
            SlotInterval.printer_id == change.printer_id,
            SlotInterval.slot_kind == change.slot_kind,
            SlotInterval.channel.is_not_distinct_from(change.channel),
            SlotInterval.voided_at.is_(None),
            SlotInterval.loaded_until.is_(None),
        )
    )

    # Only another start of the spool in the slot, so the swap is the one before it.
    if current is not None and current.spool_id == change.spool_id:
        current = row_before(session, current)

    if current is None or current.spool_id in (None, change.spool_id):
        return []

    return _confirmed_since_known(session, current)


def _confirmed_since_known(session: Session, current: SlotInterval) -> list[UUID]:
    """The confirmed prints on what this row says, or on what was there before it, since the last
    known change of the slot. Nobody knows in which of them the next spool went in, so each asks
    about it until it is accounted for there: an answer in one says nothing about another.

    One that isn't confirmed yet has both spools by itself (``with_named_since_unknown``). None when
    a print from that slot still runs, which has both as well.
    """
    changed_after, spool_ids = _since_last_known(session, current)
    rows = load_prints(
        session,
        [
            and_(
                AttemptUsage.printer_id == current.printer_id,
                AttemptUsage.is_removed.is_(False),
                AttemptUsage.uses.is_not(None),
                or_(_ended_by().is_(None), _ended_by() > changed_after),
            )
        ],
    )
    slot = (current.slot_kind, current.channel)
    in_slot = _in_slot(session, rows.attempts, slot)
    used_it = [
        attempt
        for attempt_id, attempt in rows.attempts.items()
        if spool_ids & in_slot.get(attempt_id, set())
        # Without a known slot, its line says that the spool was in it.
        or any(
            line.spool_id in spool_ids and line.channel in (None, current.channel)
            for line in rows.lines.get(attempt_id, [])
        )
    ]

    if any(stretch_of(attempt).ended_by is None for attempt in used_it):
        return []

    return sorted(attempt.attempt_id for attempt in used_it if attempt.is_settled)


def _since_last_known(session: Session, current: SlotInterval) -> tuple[datetime, set[UUID]]:
    """The last moment at which the owner surely knew what went in the slot, and the spools that
    were in it since. A row since "I don't know" only says when it was saved."""
    spool_ids: set[UUID] = set()
    row = current

    while True:
        if row.spool_id is not None:
            spool_ids.add(row.spool_id)

        known = last_known_start(session, row)

        if not known.since_unknown:
            return known.loaded_from, spool_ids

        before = row_before(session, row)

        if before is None:
            return _unknown_since(session, row), spool_ids

        row = before


def _unknown_since(session: Session, row: SlotInterval) -> datetime:
    """When the slot became unknown before this row. The earliest moment when it always was."""
    until = session.scalar(
        select(func.max(SlotInterval.loaded_until)).where(
            SlotInterval.printer_id == row.printer_id,
            SlotInterval.slot_kind == row.slot_kind,
            SlotInterval.channel.is_not_distinct_from(row.channel),
            SlotInterval.voided_at.is_(None),
            SlotInterval.loaded_until <= row.loaded_from,
        )
    )

    return until or datetime.min.replace(tzinfo=UTC)


def open_maybe_swapped(
    session: Session, attempt_ids: Collection[UUID], change: SlotChange, spool_id: UUID
) -> ReopenedPrints:
    """The spool of the change gets an open line in the prints of ``prints_maybe_swapped``."""
    lines = maybe_swapped_lines(session, attempt_ids, change, spool_id)

    if not lines:
        return NOTHING_REOPENED

    return book_lines(session, spool_id, close=(), open_=lines, joined_in=set(attempt_ids))


def maybe_swapped_lines(
    session: Session, attempt_ids: Collection[UUID], change: SlotChange, spool_id: UUID
) -> list[OpenLine]:
    """The lines for the spool of the change in the prints of ``prints_maybe_swapped``, without
    those in which the owner answered about it already. They are lines of the slot's own spool, so
    another start of it can take them away again."""
    slot = (change.slot_kind, change.channel)

    return [
        OpenLine(attempt_id, spool_id, change.channel)
        for attempt_id in attempt_ids
        if not was_answered(session, attempt_id, slot, spool_id, beside=None)
    ]


def _ended_by() -> ColumnElement[datetime | None]:
    """``PrintStretch.ended_by``, for a query."""
    is_settled = and_(AttemptUsage.settlement_number > 0, AttemptUsage.is_voided.is_(False))

    return case((is_settled, AttemptUsage.effective_at), else_=AttemptUsage.reported_ended_by)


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


def _confirmed_without_start(session: Session, current: SlotInterval) -> Sequence[UUID]:
    """The confirmed prints that may have begun before this content went in, because nobody knows
    when they did."""
    return session.scalars(
        select(AttemptUsage.attempt_id)
        .where(
            AttemptUsage.printer_id == current.printer_id,
            AttemptUsage.settlement_number > 0,
            AttemptUsage.is_voided.is_(False),
            AttemptUsage.is_removed.is_(False),
            AttemptUsage.started_at.is_(None),
            AttemptUsage.effective_at > current.loaded_from,
        )
        .order_by(AttemptUsage.attempt_id)
    ).all()


def lock_prints(session: Session, attempt_ids: Iterable[UUID]) -> None:
    """In ID order, with their planned runs."""
    attempts = [lock_attempt(session, attempt_id) for attempt_id in sorted(attempt_ids)]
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
        self._joined_without_line = self._joined_by_itself(
            {*self._attempt_ids, *_confirmed_without_start(session, current)}
        )

    def follow(
        self,
        open_so_far: Sequence[OpenLine],
        *,
        since_unknown: bool,
        maybe_swapped: Sequence[OpenLine] = (),
    ) -> ReopenedPrints:
        """Opens and closes lines as the slot says now. ``open_so_far``: those of the old start,
        also those of its own spool, which joined by an undo.

        "I don't know" since when takes no spool out of a print, so every open line stays.

        So does a spool that was in a confirmed print by its start alone, without a line. It gets
        one now, because it may still have been in the print (D4, "Slots"). The same goes for the
        prints before the start that was said: ``maybe_swapped`` (``maybe_swapped_lines``).
        """
        if since_unknown:
            to_open = list(dict.fromkeys([*self._joined_without_line, *maybe_swapped]))
            booked = book_lines(
                self._session,
                self._spool_id,
                close=(),
                open_=to_open,
                joined_in=joined_prints(to_open, self._spool_id),
            )

            return replace(booked, kept=tuple(open_so_far))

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

        booked = book_lines(
            self._session,
            self._spool_id,
            close=closed,
            open_=opened,
            joined_in=joined_prints(open_so_far, self._spool_id),
        )

        return replace(booked, kept=tuple(kept))

    def _joined_by_itself(self, attempt_ids: Collection[UUID]) -> list[OpenLine]:
        """Of the prints that hold the spool of this slot, but have no line for it yet."""
        rows = load_prints(self._session, [AttemptUsage.attempt_id.in_(attempt_ids)])

        return [
            OpenLine(attempt_id, self._spool_id, use.spool.use.channel)
            for attempt_id, attempt in rows.attempts.items()
            for use in open_uses(rows, attempt)
            if use.is_unknown_use
            and use.spool.spool_id == self._spool_id
            and (use.spool.use.slot_kind, use.spool.use.channel) == self._slot
        ]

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
