"""What one act of the owner changed about prints, kept so that all of it can be taken back.

A step has a snapshot of every print it is about, from before the act, and what the act left behind.
When one of them is different by then, nothing is taken back.
"""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.ids import new_id
from filamentry.printer.contents import contents_of
from filamentry.printer.models import Attempt, AttemptContentRow, Match, UndoStep
from filamentry.printer.results import is_by_hand


class UndoKind(StrEnum):
    CONFIRMED = "confirmed"
    LOGGED = "logged"
    ACCEPTED = "accepted"
    LINKED = "linked"
    KEPT_APART = "kept_apart"
    MERGED = "merged"
    REMOVED = "removed"


# The print history keeps a way back after the toast has gone.
ALSO_LATER = (
    UndoKind.LINKED,
    UndoKind.KEPT_APART,
    UndoKind.LOGGED,
    UndoKind.CONFIRMED,
    UndoKind.ACCEPTED,
)

_KEPT_FOR = timedelta(days=1)

_MOMENTS = ("started_at", "ended_after", "ended_by", "removed_at", "form_folded_at", "confirmed_at")
_IDS = (
    "printer_id",
    "observed_job_id",
    "plate_id",
    "planned_run_id",
    "photo_file_id",
    "merged_into_id",
    "removed_from_run_id",
)
_PLAIN = (
    "state",
    "label",
    "photo_media_type",
    "elapsed_s",
    "joined_late",
    "possible_duplicate",
    "contents_known",
    "notes",
    "owner_result",
    "waiting_result",
    "waiting_because",
    "start_estimates",
    "known_when_named",
)

# What the usage was. It is taken back and booked again through the ledger, never written back.
_USAGE = ("usage_confirmed", "usage_lines", "settlement_number")

# What the printer can change by itself is no reason to refuse an undo. Of a print logged by hand
# they are the owner's own.
OF_THE_PRINTER = {
    "state",
    "started_at",
    "ended_after",
    "ended_by",
    "elapsed_s",
    "joined_late",
    "possible_duplicate",
    "label",
    "observed_job_id",
    "printer_id",
}
_NEVER_COMPARED = {"form_folded_at", "confirmed_at", "usage_lines"}

type Snapshot = dict[str, Any]


def _active_match(session: Session, attempt_id: UUID) -> UUID | None:
    return session.scalar(
        select(Match.id).where(Match.attempt_id == attempt_id, Match.undone_at.is_(None))
    )


def snapshot(session: Session, attempt: Attempt) -> Snapshot:
    session.flush()
    match = _active_match(session, attempt.id)
    taken: Snapshot = {"id": str(attempt.id), "match_id": None if match is None else str(match)}
    taken |= {name: getattr(attempt, name) for name in (*_PLAIN, *_USAGE)}

    for name in _IDS:
        value = getattr(attempt, name)
        taken[name] = None if value is None else str(value)

    for name in _MOMENTS:
        moment = getattr(attempt, name)
        taken[name] = None if moment is None else moment.isoformat()

    # Omit defaults so old snapshots still compare equal.
    if attempt.logged_model_id:
        taken["logged_model_id"] = str(attempt.logged_model_id)
    if attempt.outside_plan:
        taken["outside_plan"] = True

    taken["contents"] = [
        {
            "revision_id": str(row.revision_id),
            "model_name": row.model_name,
            "part_name": row.part_name,
            "revision_label": row.revision_label,
            "copies": row.copies,
            "good": row.good,
            "failed": row.failed,
            "fit": row.fit,
            "fit_before": row.fit_before,
        }
        for row in contents_of(session, attempt.id)
    ]

    return taken


def left_behind(session: Session, attempt: Attempt) -> Snapshot:
    """What an undo needs unchanged."""
    not_compared = _NEVER_COMPARED if is_by_hand(attempt) else _NEVER_COMPARED | OF_THE_PRINTER

    result = {
        name: value
        for name, value in snapshot(session, attempt).items()
        if name not in not_compared
    }
    # The split can change while the settlement total stays the same.
    entries = [row["entries"] for row in attempt.usage_lines if row.get("entries")]
    if entries:
        result["entries"] = entries

    return result


def current_step(session: Session, attempt: Attempt) -> UndoStep | None:
    """A read or a no-op sees the same history as the write, without creating an act."""
    if attempt.removed_at:
        return None

    key = str(attempt.id)
    step = session.scalar(
        select(UndoStep)
        .where(UndoStep.undone_at.is_(None), UndoStep.after["prints"][key].is_not(None))
        # Act IDs are UUIDv7. Aging a receipt must not reorder the acts on a print.
        .order_by(UndoStep.id.desc())
        .limit(1)
    )
    if step is None or step.kind not in ALSO_LATER:
        return None

    return step if still_applies(session, attempt, step.after["prints"][key]) else None


def still_applies(session: Session, attempt: Attempt, expected: Snapshot) -> bool:
    """Only an exact rebooking by Undo can stand in for the original settlement."""
    current = left_behind(session, attempt)
    if current == expected:
        return True

    original: int | None = expected["settlement_number"]
    number: int | None = current["settlement_number"]
    if original is None or number is None or number <= original:
        return False

    if current != {**expected, "settlement_number": number}:
        return False

    # A correction, even to the same grams, must break the chain. Follow only receipts
    # recorded when Undo restored the old lines through the ledger.
    receipt = UndoStep.after["rebooked"][str(attempt.id)]
    restored = session.scalars(
        select(receipt).where(UndoStep.undone_at.is_not(None), receipt.is_not(None))
    )
    previous: dict[int, int] = {
        row["to"]: row["from"] for row in restored if row["from"] < row["to"]
    }
    while number > original and number in previous:
        number = previous[number]

    return number == original


def restore(session: Session, attempt: Attempt, before: Snapshot) -> None:
    """Writes back everything but the usage, which goes through the ledger."""
    model = before.get("logged_model_id")
    attempt.logged_model_id = UUID(model) if model else None
    attempt.outside_plan = before.get("outside_plan", False)
    for name in (*_PLAIN, *_IDS, *_MOMENTS):
        value = before[name]

        if value is not None and name in _IDS:
            value = UUID(value)
        elif value is not None and name in _MOMENTS:
            value = datetime.fromisoformat(value)

        setattr(attempt, name, value)

    for row in contents_of(session, attempt.id):
        session.delete(row)

    session.flush()
    session.add_all(
        AttemptContentRow(
            **{**row, "attempt_id": attempt.id, "revision_id": UUID(row["revision_id"])}
        )
        for row in before["contents"]
    )
    _restore_match(session, attempt.id, before["match_id"])
    session.flush()


def _restore_match(session: Session, attempt_id: UUID, match_id: str | None) -> None:
    present = _active_match(session, attempt_id)

    if present is not None and str(present) != match_id:
        session.get_one(Match, present).undone_at = utc_now()
        session.flush()

    if match_id is not None:
        session.get_one(Match, UUID(match_id)).undone_at = None


# --- Recording one act ----------------------------------------------------------------------------


@dataclass
class Act:
    """One act that is being done. ``undo_id`` is None when it turned out to change nothing."""

    kind: UndoKind
    before: list[Snapshot] = field(default_factory=list)
    event_id: UUID | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    undo_id: UUID | None = None


@contextmanager
def undoable(session: Session, kind: UndoKind, attempts: Sequence[Attempt]) -> Iterator[Act]:
    """Around one act about these prints, which are locked."""
    act = Act(kind, [snapshot(session, attempt) for attempt in attempts])
    unchanged = {one["id"]: one for one in act.before}

    yield act

    after = [snapshot(session, attempt) for attempt in attempts]

    if any(unchanged.get(one["id"]) != one for one in after) or act.extra:
        keep_step(session, act, attempts)


def keep_step(session: Session, act: Act, attempts: Sequence[Attempt]) -> None:
    act.undo_id = new_id()
    # The ones that are only offered right after the act would otherwise stay for good.
    session.execute(
        delete(UndoStep).where(
            UndoStep.kind.not_in(ALSO_LATER),
            UndoStep.created_at < utc_now() - _KEPT_FOR,
            UndoStep.after["rebooked"].is_(None),
        )
    )
    session.add(
        UndoStep(
            id=act.undo_id,
            kind=act.kind,
            event_id=act.event_id,
            before=act.before,
            after={
                "prints": {str(one.id): left_behind(session, one) for one in attempts},
                **act.extra,
            },
        )
    )
    session.flush()
