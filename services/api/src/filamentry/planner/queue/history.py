"""Reversible queue edits in the existing planner history."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    OWNER,
    ActivityEntry,
    ActivityEvent,
    UndoRule,
)
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.planner import projects, removing
from filamentry.planner.accepting import holding
from filamentry.planner.builds import draft_rows, runs, snapshots, stored
from filamentry.planner.builds.counted import PieceKey
from filamentry.planner.builds.finishing import settle_projects
from filamentry.planner.models import ProjectPlateRow, ProjectRow, QueueRow
from filamentry.planner.plan_contracts import PieceReason
from filamentry.planner.plan_models import PieceRow, PlanRunRow, ProjectRevisionRow
from filamentry.planner.queue import changes, commitments
from filamentry.planner.queue.materialize import materialize

ACTION = "project.queue_changed"


def state(wish: QueueRow, project: ProjectRow | None) -> dict[str, Any]:
    return {
        "dismissed_retries": wish.dismissed_retries or [],
        "sets": wish.sets,
        "has_project": project is not None,
        "promoted": wish.promoted_at.isoformat() if wish.promoted_at else None,
        "skipped": wish.skipped,
        "removed": wish.removed or bool(project and project.state == stored.STOPPED),
        "reason": wish.reason,
        "missing": wish.missing,
    }


def record(
    session: Session,
    wish: QueueRow,
    project: ProjectRow | None,
    operation: str,
    before: dict[str, Any],
    old: snapshots.Snapshot | None,
    keys: list[PieceKey],
    released: dict[str, Any] | None = None,
) -> UUID:
    after = state(wish, project)
    facts: dict[str, Any] = {
        "model_id": str(wish.model_id),
        "before": before,
        "schedule": released or {},
        "after": after,
        "pieces": [str(changes.piece_id(key)) for key in keys],
    }
    if operation == "add":
        facts["created_version"] = project.version if project else None
        facts["created_runs"] = [str(run) for run in projects.run_ids_of(session, wish.id)]
    if not before["has_project"] and project and before["sets"] != wish.sets:
        facts["new_project"] = snapshots.take(session, [project.id])

    if old is not None:
        new = snapshots.take(session, [wish.id])
        facts["restore"] = snapshots.difference(old, new)
        facts["repeat"] = snapshots.difference(new, old)

    name = projects.model_item(wish.model_id, projects.model_name(session, wish.model_id))
    verbs = {
        "add": "Added to queue",
        "next": "Moved up the queue",
        "skip": "Skipped for now",
        "resume": "Returned to queue",
        "remove_retry": "Removed retry",
        "remove": "Removed from queue",
        "increment": "Added a set",
        "decrement": "Removed a set",
        "reuse_pieces": "Used earlier pieces",
    }
    value = f"project.queue:{wish.id}"
    return activity.record(
        session,
        ActivityEvent(
            actor=OWNER,
            action="project.queue_changed",
            target_type=projects.PROJECT,
            target_id=wish.id,
            sentence=t"{verbs[operation]} · {name}",
            changes={"queue": change(before, after)},
            facts=facts,
            undo=UndoRule(possible=True, depends_on=(value,)),
            ends_undo={value: CHANGED_SINCE},
        ),
    )


def restore(
    session: Session, root: ActivityEntry, *, is_undo: bool, expected_version: int | None
) -> tuple[dict[str, Any], str]:
    if root.target_id is None or (wish := session.get(QueueRow, root.target_id)) is None:
        raise ConflictError("This queue item no longer exists.")

    locked = set(projects.run_ids_of(session, wish.id))
    locked.update(holding.held_without_a_print(session))
    released = root.facts["schedule"].get("released", [])
    locked.update(UUID(line["planned_run_id"]) for line in released)
    projects.lock_model(session, wish.model_id, also_runs=locked)
    project = session.get(ProjectRow, wish.id, populate_existing=True)
    before, after = root.facts["before"], root.facts["after"]
    source, target = (after, before) if is_undo else (before, after)
    current = state(wish, project)
    if any(current[key] != source[key] for key in source if source[key] != target[key]):
        raise ConflictError("This item changed. Review the queue before changing it again.")

    if project and is_undo and "created_version" in root.facts:
        ids = projects.run_ids_of(session, project.id)
        if (
            project.version != expected_version
            or {str(run) for run in ids} != set(root.facts["created_runs"])
            or runs.started_runs(session, ids)
            or holding.reserved_for(session, ids)
            or any(row.project_id == project.id for row in draft_rows.read_all(session))
        ):
            raise ConflictError("This build changed. Adjust the remaining copies in the queue.")

    delta = root.facts.get("restore" if is_undo else "repeat", {})
    if project and project.state == stored.FINISHED and not root.facts["pieces"]:
        raise ConflictError("This build is complete. Its printed copies must stay.")
    if delta and project and not source["reason"] and project.sets != source["sets"]:
        raise ConflictError("The number of sets changed. Adjust the remaining copies in the queue.")

    dropped = [UUID(key) for key in delta.get("runs", {}).get("added", [])]
    if dropped and runs.started_runs(session, dropped):
        raise ConflictError("A copy has started. Change the remaining copies in the queue.")
    if delta and project:
        sets = delta.get("projects", {}).get("changed", {}).get(str(project.id), {}).get("sets")
        copies = {}
        for key, fields in delta.get("plates", {}).get("changed", {}).items():
            if "copies" in fields and (plate := session.get(ProjectPlateRow, UUID(key))):
                old, new = fields["copies"]
                copies[plate.plate_id] = old - new
        changes.shift_draft(session, project.id, sets[0] - sets[1] if sets else 0, copies)
    if dropped:
        removing.take_out_of_plan(session, OWNER, dropped)
    if delta:
        snapshots.put_back(session, delta)

    if project and source["removed"] != target["removed"]:
        if target["removed"]:
            removing.take_out_of_plan(session, OWNER, projects.run_ids_of(session, project.id))
        elif projects.model_name(session, wish.model_id) is None:
            raise ConflictError("Restore the model before returning it to the queue.")
        project.state = stored.STOPPED if target["removed"] else stored.OPEN
        project.stopped_at = utc_now() if target["removed"] else None
    if project and root.facts["pieces"]:
        ids = [UUID(value) for value in root.facts["pieces"]]
        if is_undo:
            _release(session, project, ids)
        else:
            changes.reuse(session, project, ids)

    if source.get("dismissed_retries") != target.get("dismissed_retries"):
        wish.dismissed_retries = target.get("dismissed_retries")
    wish.removed = target["removed"] and not project
    wish.skipped = target["skipped"]
    wish.promoted_at = datetime.fromisoformat(target["promoted"]) if target["promoted"] else None
    if source["sets"] != target["sets"]:
        wish.sets = target["sets"]
        wish.reason = target["reason"]
        wish.missing = target["missing"]
    if root.facts.get("new_project"):
        if is_undo and project:
            _return_to_waiting(session, project, root.facts["new_project"])
            # Removing the execution rows must not reuse a client-visible version.
            wish.version += project.version + 1
        elif not is_undo and not project:
            materialize(session, wish, None)
    wish.updated_at = utc_now()
    session.flush()

    if is_undo:
        commitments.restore(session, root.facts["schedule"])

    return {"queue": change(source, target)}, "Queue updated."


def _return_to_waiting(session: Session, project: ProjectRow, created: snapshots.Snapshot) -> None:
    """Only take back execution rows still exactly as this resize created them."""
    ids = projects.run_ids_of(session, project.id)
    if (
        snapshots.take(session, [project.id]) != created
        or runs.started_runs(session, ids)
        or holding.reserved_for(session, ids)
        or any(one.project_id == project.id for one in draft_rows.read_all(session))
        or session.scalar(select(PlanRunRow.id).where(PlanRunRow.project_id == project.id))
        or session.scalar(select(PieceRow.id).where(PieceRow.project_id == project.id))
        or session.scalar(
            select(ProjectRevisionRow.id).where(
                ProjectRevisionRow.project_id == project.id,
                (
                    ProjectRevisionRow.counts.is_not(None)
                    | ProjectRevisionRow.uses_printed_before.is_not(None)
                    | ProjectRevisionRow.may_be_printed.is_(True)
                ),
            )
        )
    ):
        raise ConflictError("This build changed. Adjust the remaining copies in the queue.")

    session.delete(project)
    session.flush()


def _release(session: Session, project: ProjectRow, ids: list[UUID]) -> None:
    rows = session.scalars(
        select(PieceRow).where(
            PieceRow.project_id == project.id, PieceRow.reason == PieceReason.PRINTED_BEFORE
        )
    )
    remaining = set(ids)
    for row in rows:
        key = PieceKey(row.attempt_id, row.revision_id, row.piece_number)
        piece_id = changes.piece_id(key)
        if piece_id in remaining:
            session.delete(row)
            remaining.remove(piece_id)

    if remaining:
        raise ConflictError("A piece moved since. Check which build uses it now.")
    session.flush()
    settle_projects(session, [project.id])
