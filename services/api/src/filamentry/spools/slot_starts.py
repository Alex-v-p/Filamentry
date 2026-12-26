"""Since when something is in a slot, and what was there when that turns out to be later."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import ActivityEntry
from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError
from filamentry.spools import history
from filamentry.spools.contracts import SlotChange, SlotStart
from filamentry.spools.inputs import past_instant
from filamentry.spools.models import SlotInterval, Spool

# --- What the owner says -------------------------------------------------------------------------


def stated_moment(change: SlotChange) -> datetime:
    """On the clock of the printer. "I don't know" counts from the moment of saving."""
    now = change.now or utc_now()

    if change.since_unknown and change.since is not None:
        raise InvalidInputError("Give the time, or say that you don't know it.")

    return past_instant(change.since, now)


def start_given(change: SlotChange) -> SlotStart:
    if change.since_unknown:
        return SlotStart.UNKNOWN

    return SlotStart.JUST_NOW if change.since is None else SlotStart.ENTERED


def starts_later(current: SlotInterval, change: SlotChange, since: datetime) -> bool:
    """The same content, but it only went in after the moment that was said."""
    return current.spool_id == change.spool_id and current.loaded_from < since


def says_the_same(current: SlotInterval, change: SlotChange, since: datetime) -> bool:
    """Whether the owner says nothing new about the start of what is in the slot already.

    "Just now" is only the first choice in the form, so it doesn't correct an earlier answer.
    """
    given = start_given(change)

    if given is SlotStart.JUST_NOW:
        return True

    is_same_time = given is SlotStart.UNKNOWN or current.loaded_from == since

    return current.start_given == given and is_same_time


# --- What was there before -----------------------------------------------------------------------


def would_have_stayed_until(
    session: Session, before: SlotInterval, current: SlotInterval, since: datetime
) -> datetime:
    """Until when ``before`` was in the slot, if ``current`` only went in at ``since``.

    The history tells what the owner had said until then: the slot can also have been set to
    unknown at the very moment at which the next content went in.
    """
    assert before.loaded_until is not None  # noqa: S101 - something came after it
    until: datetime | None = before.loaded_until
    row: SlotInterval | None = current

    # A start or a content that was corrected replaced another row, which has the older answer.
    while row is not None:
        entry = _entry_of(session, row, before)

        if entry is None:
            break

        ended = entry.facts["ended_intervals"].get(str(before.id))

        # Not there when the row that this one replaced had ended it at the same moment already.
        if ended is not None:
            until = None if ended["until"] is None else datetime.fromisoformat(ended["until"])

        row = _replaced(session, entry, row)

    ends = [since] if until is None else [since, until]

    if before.spool_id is not None:
        ends += _left_since(session, before)

    return max(before.loaded_until, min(ends))


def last_known_start(session: Session, current: SlotInterval) -> SlotInterval:
    """The row with the last time that the owner gave for this content, before "I don't know". The
    present row when there is none."""
    row = current

    while row.since_unknown:
        entry = _entry_of(session, row)
        replaced = None if entry is None else _replaced(session, entry, row)

        if replaced is None or replaced.spool_id != current.spool_id:
            return current

        row = replaced

    return row


def was_replaced_at(session: Session, row: SlotInterval, moments: Sequence[datetime]) -> list[bool]:
    """Per moment, whether another answer about the slot counted then in place of this row. After
    an undo of that answer the row counts again, until it is put back."""
    if row.spool_id is None:
        return [False for _ in moments]

    entries = history.slot_entries(session, row.spool_id)
    undone_by = {entry.undoes_event_id: entry for entry in entries}
    replacing = [
        entry for entry in entries if str(row.id) in entry.facts.get("voided_intervals", [])
    ]

    def counted_at(entry: ActivityEntry, moment: datetime) -> bool:
        counts = False
        step: ActivityEntry | None = entry

        # The change itself, its undo, putting it back, and so on.
        while step is not None and step.recorded_at <= moment:
            counts = not counts
            step = undone_by.get(step.id)

        return counts

    return [any(counted_at(entry, moment) for entry in replacing) for moment in moments]


def can_have_given(session: Session, row: SlotInterval | None) -> bool:
    """Whether grams can move to what this row says: a spool that isn't used up by now."""
    if row is None or row.spool_id is None:
        return False

    spool = session.get(Spool, row.spool_id)

    return spool is not None and spool.retired_at is None


def _entry_of(
    session: Session, row: SlotInterval, before: SlotInterval | None = None
) -> ActivityEntry | None:
    """The change that recorded this row. An empty one is found by the spool from ``before`` it."""
    about = row.spool_id or (None if before is None else before.spool_id)

    return None if about is None else history.entry_of_slot_content(session, about, row.id)


def _replaced(session: Session, entry: ActivityEntry, row: SlotInterval) -> SlotInterval | None:
    """The row of the same slot that ``row`` took the place of: the same content with an earlier
    answer about its start, or a wrong content that was corrected at the same moment."""
    return session.scalar(
        select(SlotInterval)
        .where(
            SlotInterval.id.in_([UUID(row_id) for row_id in entry.facts["voided_intervals"]]),
            SlotInterval.printer_id == row.printer_id,
            SlotInterval.slot_kind == row.slot_kind,
            SlotInterval.channel.is_not_distinct_from(row.channel),
            or_(
                SlotInterval.spool_id.is_not_distinct_from(row.spool_id),
                SlotInterval.loaded_from == row.loaded_from,
            ),
        )
        .order_by(SlotInterval.loaded_from, SlotInterval.id)
        .limit(1)
    )


def _left_since(session: Session, row: SlotInterval) -> list[datetime]:
    """When the spool of this row went in another place. One that is used up by now didn't stay any
    longer than was said: a print can't move to it."""
    assert row.spool_id is not None and row.loaded_until is not None  # noqa: S101 - by the caller

    if session.get_one(Spool, row.spool_id).retired_at is not None:
        return [row.loaded_until]

    return list(
        session.scalars(
            select(SlotInterval.loaded_from).where(
                SlotInterval.spool_id == row.spool_id,
                SlotInterval.voided_at.is_(None),
                SlotInterval.loaded_from >= row.loaded_until,
            )
        )
    )
