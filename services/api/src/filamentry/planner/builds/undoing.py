"""Undo of what the owner did to projects and the draft (D9, "Undo").

``planner.undoing`` and ``modules.py`` register these actions. A preview does the same in a
savepoint and takes it back, so it can't promise something else than the undo does.
"""

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import CHANGED_SINCE, ActivityEntry, ActivityEvent, Actor
from filamentry.activity.sentences import change
from filamentry.core.errors import ConflictError
from filamentry.planner import draft, plan_store
from filamentry.planner.builds import draft_rows
from filamentry.planner.builds.answers import answer_row
from filamentry.planner.builds.counted import PieceKey
from filamentry.planner.builds.finishing import settle_projects
from filamentry.planner.builds.pieces import SPARE_MOVED, give_to, rows_of
from filamentry.planner.builds.progress import progress_of
from filamentry.planner.builds.revisions import REVISION_ANSWERED, stored_answer
from filamentry.planner.builds.stored import lock_projects
from filamentry.planner.contracts import PlannerUndo
from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_contracts import PieceReason
from filamentry.planner.queue import history as queue_history

ACTIONS = (SPARE_MOVED, REVISION_ANSWERED, draft.DISCARDED, queue_history.ACTION)


def preview_undo(session: Session, actor: Actor, event_id: UUID) -> PlannerUndo:
    tried = session.begin_nested()

    try:
        effect = undo(session, actor, event_id)
    finally:
        tried.rollback()

    return PlannerUndo(event_id=None, changes=effect.changes, detail=effect.detail)


def undo(session: Session, actor: Actor, event_id: UUID) -> PlannerUndo:
    """Undoing an undo puts it back."""
    plan_store.lock_planner(session)
    root = activity.require_undoable(session, event_id)
    expected_version = root.facts.get("created_version")
    facts: dict[str, Any] = {}
    is_undo = True

    while root.undoes_event_id is not None:
        root = activity.get_event(session, root.undoes_event_id)
        is_undo = not is_undo

    # What the entry about the undo is called: "project.undone".
    subject = "project"

    if root.action == queue_history.ACTION:
        changes, detail = queue_history.restore(
            session, root, is_undo=is_undo, expected_version=expected_version
        )
        if not is_undo and "created_version" in root.facts and root.target_id:
            project = session.get(ProjectRow, root.target_id)
            facts["created_version"] = project.version if project else None
    elif root.action == SPARE_MOVED:
        changes, detail = _undo_move(session, root, is_undo=is_undo)
    elif root.action == REVISION_ANSWERED:
        changes, detail = _undo_answer(session, root, is_undo=is_undo)
    elif root.action == draft.DISCARDED:
        subject = "draft"
        changes, detail = _undo_discarding(session, root, is_undo=is_undo)
    else:
        raise ConflictError("This can't be undone here.", code="not_undone_here")

    words = activity.undo_text(session, event_id, change=detail)
    recorded = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=f"{subject}.{'undone' if is_undo else 'put_back'}",
            target_type=root.target_type,
            target_id=root.target_id,
            sentence=words.sentence,
            detail=words.detail,
            changes=changes,
            facts=facts,
            undoes_event_id=event_id,
        ),
    )

    return PlannerUndo(event_id=recorded, changes=changes, detail=detail)


def _undo_move(
    session: Session, root: ActivityEntry, *, is_undo: bool
) -> tuple[dict[str, Any], str]:
    giver, taker = (UUID(root.changes["project"][side]) for side in ("from", "to"))
    source, target = (taker, giver) if is_undo else (giver, taker)
    lock_projects(session, {giver, taker})
    attempt_id, revision_id = UUID(root.facts["attempt_id"]), UUID(root.facts["revision_id"])
    stored = rows_of(session, attempt_id, revision_id)

    for number in root.facts["numbers"]:
        row = stored.get(number)
        # A piece without a row counts for the project of its planned print.
        reason = root.facts["reasons"].get(str(number))

        if is_undo and (row is None or row.project_id != source):
            raise _changed()

        if row is None:
            key = PieceKey(attempt_id, revision_id, number)
            give_to(session, [key], target, PieceReason.MOVED)
        elif is_undo and reason is None:
            session.delete(row)
        else:
            row.project_id = target
            row.reason = reason if is_undo and reason is not None else PieceReason.MOVED

    session.flush()
    settle_projects(session, {giver, taker})
    count = len(root.facts["numbers"])

    place = "1 piece counts" if count == 1 else f"{count} pieces count"

    return {"project": change(str(source), str(target))}, f"{place} for the other project."


def _undo_answer(
    session: Session, root: ActivityEntry, *, is_undo: bool
) -> tuple[dict[str, Any], str]:
    assert root.target_id is not None  # noqa: S101 - it names the project
    project = lock_projects(session, [root.target_id])[root.target_id]
    now, wanted = root.facts["after"], root.facts["before"]

    if not is_undo:
        now, wanted = wanted, now

    row = answer_row(session, project, UUID(root.facts["revision_id"]))

    if stored_answer(row) != now:
        raise _changed()

    ready_before = progress_of(session, project.id).pieces_ready
    row.counts = wanted["counts"]
    row.may_be_printed = wanted["may_be_printed"]
    session.flush()
    ready = progress_of(session, project.id).pieces_ready
    settle_projects(session, [project.id])

    return {"good_pieces": change(ready_before, ready)}, f"Good pieces {ready_before} to {ready}."


def _undo_discarding(
    session: Session, root: ActivityEntry, *, is_undo: bool
) -> tuple[dict[str, Any], str]:
    stored: dict[str, Any] = root.facts["draft"]
    before = len(draft_rows.read_all(session))

    if is_undo:
        draft.add_to_draft(session, stored)
    else:
        present = {
            one.field: one.change.model_dump(mode="json") for one in draft_rows.read_all(session)
        }
        # What the owner changed since is his later choice.
        draft_rows.remove(session, [name for name in stored if present.get(name) == stored[name]])
        draft_rows.bump(session)

    after = len(draft_rows.read_all(session))

    return {"changes": change(before, after)}, f"{after} changes in your draft."


def _changed() -> ConflictError:
    return ConflictError(
        "This changed since, so it can't be undone.",
        code="cannot_be_undone",
        context={"reason": CHANGED_SINCE},
    )
