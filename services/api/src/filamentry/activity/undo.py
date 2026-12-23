"""Whether entries were undone or corrected, and whether they still can be undone.

All of it follows from newer entries. An undo is a numbered step on the entry it started from: 1
undid it, 2 put it back, 3 undid it again. The last step decides, so the number says everything.
"""

from collections import defaultdict
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import ColumnElement, any_, case, func, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.orm import Session, aliased

from filamentry.activity.contracts import UndoAvailability, UndoState
from filamentry.activity.models import ActivityRecord
from filamentry.core.errors import ConflictError, NotFoundError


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


def corrected_by(session: Session, rows: Sequence[ActivityRecord]) -> dict[UUID, UUID]:
    """The newest correction of each entry that has one."""
    corrections = session.execute(
        select(ActivityRecord.corrects_event_id, ActivityRecord.id)
        .where(
            ActivityRecord.corrects_event_id == any_(array([row.id for row in rows])),
            ~is_undone(ActivityRecord),
        )
        .order_by(ActivityRecord.recorded_at, ActivityRecord.id)
    )

    return {corrected: correction for corrected, correction in corrections if corrected}


def _root_of(row: ActivityRecord) -> UUID:
    return row.undo_root_id or row.id


def _steps(session: Session, rows: Sequence[ActivityRecord]) -> dict[UUID, list[ActivityRecord]]:
    """Every undo step on these entries, per root and in order."""
    roots = {_root_of(row) for row in rows}
    steps = defaultdict(list)

    for step in session.scalars(
        select(ActivityRecord)
        .where(ActivityRecord.undo_root_id.in_(roots))
        .order_by(ActivityRecord.undo_number)
    ):
        steps[_root_of(step)].append(step)

    return steps


def _undone_by(row: ActivityRecord, steps: Sequence[ActivityRecord]) -> ActivityRecord | None:
    if row.undo_number is not None:
        later = [step for step in steps if (step.undo_number or 0) > row.undo_number]

        return later[0] if later else None

    return steps[-1] if len(steps) % 2 == 1 else None


def _entries_in_the_way(
    session: Session, rows: Sequence[ActivityRecord]
) -> Sequence[ActivityRecord]:
    """Entries that end the undo of at least one of these, newest first."""
    names = {name for row in rows for name in row.undo_depends_on}

    if not names:
        return []

    return session.scalars(
        select(ActivityRecord)
        .where(
            ActivityRecord.ends_undo.has_any(array(sorted(names))),
            ActivityRecord.recorded_at >= min(row.recorded_at for row in rows),
            ~is_undone(ActivityRecord),
        )
        .order_by(ActivityRecord.recorded_at.desc(), ActivityRecord.id.desc())
    ).all()


def _state_when_not_undone(row: ActivityRecord, in_the_way: Sequence[ActivityRecord]) -> UndoState:
    if not row.undo_possible:
        return UndoState(UndoAvailability.IMPOSSIBLE, reason=row.undo_reason)

    for other in in_the_way:
        reasons = [other.ends_undo[name] for name in row.undo_depends_on if name in other.ends_undo]

        if reasons and (other.recorded_at, other.id) > (row.recorded_at, row.id):
            return UndoState(
                UndoAvailability.IMPOSSIBLE,
                reason=reasons[0],
                by_event_id=other.id,
                by_occurred_at=other.occurred_at,
            )

    return UndoState(UndoAvailability.POSSIBLE)


def undo_states(session: Session, rows: Sequence[ActivityRecord]) -> dict[UUID, UndoState]:
    steps = _steps(session, rows)
    in_the_way = _entries_in_the_way(session, [row for row in rows if row.undo_possible])
    states = {}

    for row in rows:
        undone_by = _undone_by(row, steps[_root_of(row)])

        if undone_by is None:
            states[row.id] = _state_when_not_undone(row, in_the_way)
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

    root = session.get_one(ActivityRecord, _root_of(row), with_for_update=True)
    state = undo_states(session, [row])[row.id]

    if state.availability is UndoAvailability.POSSIBLE:
        return root, len(_steps(session, [root])[root.id]) + 1

    by_event_id = str(state.by_event_id) if state.by_event_id else None

    if state.availability is UndoAvailability.UNDONE:
        raise ConflictError(
            "This was already undone.", code="already_undone", context={"by_event_id": by_event_id}
        )

    raise ConflictError(
        "This can't be undone any more.",
        code="cannot_be_undone",
        context={"reason": state.reason, "by_event_id": by_event_id},
    )
