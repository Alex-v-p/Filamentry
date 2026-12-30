"""The planner lock serializes reuse, quantity changes and taking physical pieces."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.errors import ChangedElsewhereError, ConflictError, Issue, NotFoundError
from filamentry.core.ids import new_id
from filamentry.core.quick_contracts import QueueCreate, QueueItem, QueuePatch
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.planner import plan_store, projects, stopping
from filamentry.planner.accepting import holding
from filamentry.planner.builds import snapshots, stored
from filamentry.planner.builds.counted import PieceKey
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, ProjectRow, QueueRow
from filamentry.planner.queue import changes, commitments, history, reading
from filamentry.planner.queue.materialize import check_quantity, choose, invalid, materialize
from filamentry.planner.queue.reading import list_items as list_items


def _find(session: Session, body: QueueCreate) -> tuple[QueueRow | None, ProjectRow | None]:
    if body.mode == "another_set":
        return None, None

    candidates = session.scalars(
        select(QueueRow)
        .outerjoin(ProjectRow, ProjectRow.id == QueueRow.id)
        .where(
            QueueRow.model_id == body.model_id,
            QueueRow.removed.is_(False),
            (ProjectRow.id.is_(None)) | (ProjectRow.state == stored.OPEN),
        )
        .order_by(QueueRow.created_at.desc(), QueueRow.id.desc())
        .execution_options(populate_existing=True)
    ).all()
    for wish in candidates:
        if (wish.part_id, wish.plate_id, wish.revision_id) == (
            body.part_id,
            body.plate_id,
            body.revision_id,
        ):
            return wish, session.get(ProjectRow, wish.id, populate_existing=True)

    # A default entry and a shortcut can describe the same work in either order.
    # A single plate of a larger set or a different pinned revision stays separate.
    if candidates:
        target = QueueRow(
            model_id=body.model_id,
            part_id=body.part_id,
            revision_id=body.revision_id,
            plate_id=body.plate_id,
        )
        plates = imports.plates_for_model(session, body.model_id)
        choose(session, target, library.parts_of(session, body.model_id), plates)
        for wish in candidates:
            if not target.revisions or target.revisions != wish.revisions:
                continue
            if wish.plate_id != target.plate_id and (
                len(plates) != 1 or plates[0].plate_id != (wish.plate_id or target.plate_id)
            ):
                continue
            return wish, session.get(ProjectRow, wish.id, populate_existing=True)

    # A plate or revision shortcut can refer to part of an already queued model.
    query = select(ProjectRow).where(
        ProjectRow.model_id == body.model_id, ProjectRow.state == stored.OPEN
    )
    if body.plate_id:
        query = query.join(ProjectPlateRow).where(
            ProjectPlateRow.plate_id == body.plate_id, ProjectPlateRow.is_removed.is_(False)
        )
        if body.part_id or body.revision_id:
            plate = imports.plate_requirements(session, [body.plate_id]).get(body.plate_id)
            if not plate:
                return None, None
            query = query.where(
                ProjectPartRow.revision_id.in_([one.revision_id for one in plate.contents])
            )
    if body.part_id or body.revision_id:
        query = query.join(ProjectPartRow, ProjectPartRow.project_id == ProjectRow.id).where(
            ProjectPartRow.is_included.is_(True)
        )
        if body.part_id:
            query = query.where(ProjectPartRow.part_id == body.part_id)
        if body.revision_id:
            query = query.where(ProjectPartRow.revision_id == body.revision_id)
    elif not body.plate_id:
        query = query.where(~ProjectRow.id.in_(select(QueueRow.id)))

    project = session.scalar(
        query.order_by(ProjectRow.created_at.desc(), ProjectRow.id.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )
    if project:
        linked = session.get(QueueRow, project.id, populate_existing=True)
        return linked or reading.existing(project), project
    return None, None


def add(session: Session, body: QueueCreate) -> QueueItem:
    check_quantity(body.sets)
    projects.lock_model(session, body.model_id)
    wish, project = _find(session, body)
    if wish:
        current_sets = project.sets if project and not wish.reason else wish.sets
        if body.sets > 1 and body.sets != current_sets:
            unit = "set" if current_sets == 1 else "sets"
            message = (
                f"Already queued for {current_sets} {unit}. "
                f"Add {body.sets} more as a separate build?"
            )
            raise ConflictError(
                message,
                code="queue_sets",
                issues=[Issue(code="queue_sets", field="sets", message=message)],
            )
        if body.priority == "next" or wish.skipped or wish.missing or wish.reason:
            request = QueuePatch(
                version=reading.version(wish, project),
                operation="next" if body.priority == "next" else "resume",
            )
            return change(session, wish.id, request)
        current = reading.current_runs(session, [wish.id])
        return reading.item(wish, project, current.get(wish.id, []))

    wish = QueueRow(
        id=new_id(),
        model_id=body.model_id,
        part_id=body.part_id,
        revision_id=body.revision_id,
        plate_id=body.plate_id,
        sets=body.sets,
        promoted_at=utc_now() if body.priority == "next" else None,
        missing=[],
    )
    project = materialize(session, wish, None, initial=True)
    session.add(wish)
    session.flush()
    before = history.state(wish, project) | {"removed": True}
    event = history.record(session, wish, project, "add", before, None, [])
    runs = reading.current_runs(session, [wish.id])
    return reading.item(wish, project, runs.get(wish.id, []), event)


def change(session: Session, item_id: UUID, body: QueuePatch) -> QueueItem:
    plan_store.lock_planner(session)
    project = session.get(ProjectRow, item_id, populate_existing=True)
    wish = session.get(QueueRow, item_id, populate_existing=True)
    if wish is None:
        if project is None:
            raise NotFoundError("This queue item no longer exists.")
        wish = reading.existing(project)

    locked = set(projects.run_ids_of(session, item_id))
    if body.operation in ("remove", "decrement"):
        locked.update(holding.held_without_a_print(session))
    projects.lock_model(session, wish.model_id, also_runs=locked)
    version = reading.version(wish, project)
    if body.version != version:
        raise ChangedElsewhereError(version)

    operation = body.operation
    if project and project.state == stored.FINISHED:
        raise ConflictError("This build is complete. Choose Add another set.")
    if (wish.removed or (project and project.state == stored.STOPPED)) and operation != "resume":
        raise ConflictError("This item was removed. Return it to the queue first.")

    if project and not wish.reason:
        wish.sets = project.sets
    before = history.state(wish, project)
    schedule = (
        commitments.BeforeRemoval(session, project.id)
        if project and operation in ("remove", "decrement")
        else None
    )
    old = None
    keys: list[PieceKey] = []
    if operation in ("next", "resume"):
        if project and project.state == stored.STOPPED:
            stopping.open_project_again(session, OWNER, project.id, version=project.version)
        wish.skipped = False
        wish.removed = False
        if operation == "next":
            wish.promoted_at = utc_now()
        if not project or wish.missing or wish.reason:
            project = materialize(session, wish, project)
    elif operation == "skip":
        wish.skipped = True
    elif operation == "remove":
        if project:
            stopping.stop_project(session, OWNER, project.id, version=project.version)
        else:
            wish.removed = True
    elif operation == "reuse_pieces":
        if not project:
            raise invalid("piece_ids", "Add a plate before counting pieces for this build.")
        keys = changes.reuse(session, project, body.piece_ids, basis=body.basis)
    else:
        if project:
            old = snapshots.take(session, [item_id])
        changes.resize(session, wish, project, 1 if operation == "increment" else -1)
        project = session.get(ProjectRow, item_id)

    wish.updated_at = utc_now()
    session.add(wish)
    session.flush()
    released = schedule.released(session) if schedule else {}
    event = history.record(session, wish, project, operation, before, old, keys, released)
    runs = reading.current_runs(session, [item_id])
    return reading.item(wish, project, runs.get(item_id, []), event)


def refresh_waiting(session: Session) -> None:
    """Called from planner follow jobs. Repeated reads of the queue itself never write."""
    plan_store.lock_planner(session)
    rows = session.scalars(
        select(QueueRow)
        .where(QueueRow.removed.is_(False), QueueRow.skipped.is_(False))
        .order_by(QueueRow.model_id, QueueRow.id)
    )
    for wish in rows:
        if not wish.reason and not wish.missing:
            continue
        project = session.get(ProjectRow, wish.id)
        if project and (project.state != stored.OPEN or wish.sets != project.sets):
            continue
        projects.lock_model(session, wish.model_id)
        materialize(session, wish, project)
        session.flush()
