"""Whether entries were undone or corrected, and whether they still can be undone.

All of it follows from newer entries. An undo is a numbered step on the entry it started from: 1
undid it, 2 put it back, 3 undid it again. The last step decides, so the number says everything.

A value (``depends_on``, ``ends_undo``) is the one set by the newest entry that is not undone. So
undoing and putting back change it too, and an entry can be undone while the value is still the
one it left behind.
"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.orm import Session, aliased

from filamentry.activity.contracts import (
    CHANGED_SINCE,
    SAMPLE_ENTRY,
    ActivityTopic,
    UndoAvailability,
    UndoState,
)
from filamentry.activity.models import ActivityRecord
from filamentry.activity.topics import topic_of
from filamentry.core.errors import ConflictError, NotFoundError


class _ValueChange(NamedTuple):
    """An entry that changed a value, with the steps that undid it and put it back."""

    entry: ActivityRecord
    steps: Sequence[ActivityRecord]


def is_undone(entry: type[ActivityRecord]) -> ColumnElement[bool]:
    """The same rule as ``undo_states``, as a condition in a query."""
    step = aliased(ActivityRecord)
    last_number = (
        select(func.coalesce(func.max(step.undo_number), 0))
        .where(step.undo_root_id == func.coalesce(entry.undo_root_id, entry.id))
        .correlate(entry)
        .scalar_subquery()
    )

    return case(
        (entry.undo_number.is_(None), last_number % 2 == 1),
        else_=last_number > entry.undo_number,
    )


def is_corrected(entry: type[ActivityRecord]) -> ColumnElement[bool]:
    correction = aliased(ActivityRecord)

    return (
        select(correction.id)
        .where(correction.corrects_event_id == entry.id, ~is_undone(correction))
        .correlate(entry)
        .exists()
    )


def root_id_of(row: ActivityRecord) -> UUID:
    return row.undo_root_id or row.id


def first_action_of(session: Session, event_id: UUID) -> str:
    """The action that the chain of undos of this entry started with, which has the handler."""
    row = session.get_one(ActivityRecord, event_id)

    return session.get_one(ActivityRecord, root_id_of(row)).action


def _steps(session: Session, rows: Sequence[ActivityRecord]) -> dict[UUID, list[ActivityRecord]]:
    """Every undo step on these entries, per root and in order."""
    roots = {root_id_of(row) for row in rows}
    steps = defaultdict(list)

    for step in session.scalars(
        select(ActivityRecord)
        .where(ActivityRecord.undo_root_id.in_(roots))
        .order_by(ActivityRecord.undo_number)
    ):
        steps[root_id_of(step)].append(step)

    return steps


def _undone_by(row: ActivityRecord, steps: Sequence[ActivityRecord]) -> ActivityRecord | None:
    if row.undo_number is not None:
        later = [step for step in steps if (step.undo_number or 0) > row.undo_number]

        return later[0] if later else None

    return steps[-1] if len(steps) % 2 == 1 else None


def _value_changes(session: Session, rows: Sequence[ActivityRecord]) -> list[_ValueChange]:
    """Everything that ever changed a value these entries depend on, newest first.

    Older entries count as well: undoing a newer one brings their value back.
    """
    names = {name for row in rows for name in row.undo_depends_on}

    if not names:
        return []

    entries = session.scalars(
        select(ActivityRecord)
        .where(ActivityRecord.ends_undo.has_any(array(sorted(names))))
        .order_by(ActivityRecord.recorded_at.desc(), ActivityRecord.id.desc())
    ).all()
    steps = _steps(session, entries)

    return [_ValueChange(entry, steps[entry.id]) for entry in entries]


def _moment(row: ActivityRecord) -> tuple[datetime, UUID]:
    return row.recorded_at, row.id


def _in_force_after(
    row: ActivityRecord, name: str, changes: Sequence[_ValueChange]
) -> _ValueChange | None:
    """The change that gave this value right after ``row`` was recorded."""
    for change in changes:
        if name not in change.entry.ends_undo or _moment(change.entry) > _moment(row):
            continue

        steps_by_then = [step for step in change.steps if _moment(step) <= _moment(row)]

        if len(steps_by_then) % 2 == 0:
            return change

    return None


def _in_force_now(name: str, changes: Sequence[_ValueChange]) -> _ValueChange | None:
    for change in changes:
        if name in change.entry.ends_undo and len(change.steps) % 2 == 0:
            return change

    return None


def _newer_for(
    row: ActivityRecord, name: str, now: _ValueChange, changes: Sequence[_ValueChange]
) -> _ValueChange:
    """The change that stands in the way of this entry, which a correction may only follow on.

    The present value can come from the correction of another, newer entry. Then "this was
    corrected" would not be true: that newer entry is what came after this one.
    """
    by_id = {change.entry.id: change for change in changes}
    found = now

    while (corrected_id := found.entry.corrects_event_id) is not None:
        if corrected_id == root_id_of(row):
            return now

        corrected = by_id.get(corrected_id)

        if (
            corrected is None
            or name not in corrected.entry.ends_undo
            or _moment(corrected.entry) <= _moment(row)
        ):
            break

        found = corrected

    # With the same reason the newest one counts: it has the present value.
    return now if found.entry.ends_undo[name] == now.entry.ends_undo[name] else found


def _measured_at(entry: ActivityRecord) -> datetime | None:
    measured_at = entry.facts.get("measured_at")

    return datetime.fromisoformat(measured_at) if isinstance(measured_at, str) else None


def _state_when_not_undone(row: ActivityRecord, changes: Sequence[_ValueChange]) -> UndoState:
    """Possible while every value is still the one this entry left behind."""
    if not row.undo_possible:
        return UndoState(UndoAvailability.IMPOSSIBLE, reason=row.undo_reason)

    if row.sample and topic_of(row.action, row.target_type) is ActivityTopic.SETTINGS:
        # The setting itself is the owner's, whatever the demo data did with it.
        return UndoState(UndoAvailability.IMPOSSIBLE, reason=SAMPLE_ENTRY)

    for name in row.undo_depends_on:
        measured_at = None
        left = _in_force_after(row, name, changes)
        now = _in_force_now(name, changes)

        if now is left:
            continue

        if now is not None and (left is None or _moment(now.entry) > _moment(left.entry)):
            # A newer value, or an earlier one that was put back since.
            newer = _newer_for(row, name, now, changes)
            reason = newer.entry.ends_undo[name]
            in_the_way = newer.steps[-1] if newer.steps else newer.entry
            # Also when it was put back since: the weight is still of that time.
            measured_at = _measured_at(newer.entry)
        else:
            # The value this entry left was itself undone since, so ``left`` has steps.
            assert left is not None  # noqa: S101 - nothing before and nothing now is equal
            reason = CHANGED_SINCE
            in_the_way = left.steps[-1]

        return UndoState(
            UndoAvailability.IMPOSSIBLE,
            reason=reason,
            by_event_id=in_the_way.id,
            by_occurred_at=in_the_way.occurred_at,
            by_measured_at=measured_at,
            newer_changes={
                name: values for name, values in in_the_way.changes.items() if name in row.changes
            },
        )

    return UndoState(UndoAvailability.POSSIBLE)


def undo_states(session: Session, rows: Sequence[ActivityRecord]) -> dict[UUID, UndoState]:
    steps = _steps(session, rows)
    changes = _value_changes(session, [row for row in rows if row.undo_possible])
    states = {}

    for row in rows:
        undone_by = _undone_by(row, steps[root_id_of(row)])

        if undone_by is None:
            states[row.id] = _state_when_not_undone(row, changes)
        else:
            states[row.id] = UndoState(
                UndoAvailability.UNDONE,
                by_event_id=undone_by.id,
                by_occurred_at=undone_by.occurred_at,
            )

    return states


def lock_for_undo(session: Session, event_id: UUID) -> tuple[ActivityRecord, int]:
    """The entry the undo started from and the number of the next step, or a refusal.

    The lock on that entry makes a second undo wait, so pressing twice makes one undo.
    """
    row = session.get(ActivityRecord, event_id)

    if row is None:
        raise NotFoundError("This history entry does not exist.")

    root = session.get_one(ActivityRecord, root_id_of(row), with_for_update=True)
    state = undo_states(session, [row])[row.id]

    if state.availability is UndoAvailability.POSSIBLE:
        return root, len(_steps(session, [root])[root.id]) + 1

    raise refusal(state)


def refusal(state: UndoState) -> ConflictError:
    """What stands in the way, as the history shows it too."""
    in_the_way = {
        "by_event_id": str(state.by_event_id) if state.by_event_id else None,
        "by_occurred_at": state.by_occurred_at.isoformat() if state.by_occurred_at else None,
    }

    if state.availability is UndoAvailability.UNDONE:
        return ConflictError("This was already undone.", code="already_undone", context=in_the_way)

    measured_at = state.by_measured_at.isoformat() if state.by_measured_at else None

    return ConflictError(
        "This can't be undone any more.",
        code="cannot_be_undone",
        context={
            "reason": state.reason,
            **in_the_way,
            "by_measured_at": measured_at,
            "newer_changes": state.newer_changes,
        },
    )
