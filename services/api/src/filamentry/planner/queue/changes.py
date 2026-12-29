"""Quantity and piece changes under the planner, run and model locks."""

from uuid import UUID, uuid5

from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.imports import service as imports
from filamentry.planner import removing
from filamentry.planner.builds import adding, pieces, printed_before, runs, stored, wanted
from filamentry.planner.builds.counted import PieceKey
from filamentry.planner.builds.finishing import settle_projects
from filamentry.planner.builds.part_choice import part_rows
from filamentry.planner.builds.progress import standing_of
from filamentry.planner.items import MOST_COPIES
from filamentry.planner.models import ProjectRow, QueueRow
from filamentry.planner.plan_contracts import PieceReason
from filamentry.planner.queue.materialize import check_quantity, invalid, materialize


def resize(session: Session, wish: QueueRow, project: ProjectRow | None, delta: int) -> None:
    if wish.sets + delta < 1:
        raise ConflictError("One set remains. Choose Remove from queue to take it out.")

    check_quantity(wish.sets + delta)
    wish.sets += delta
    if not project:
        materialize(session, wish, project)
        return

    if wish.sets > MOST_COPIES:
        wish.reason = f"{wish.sets} sets requested. One build can hold up to 99 sets."
        return

    wish.reason = None
    if wish.sets == project.sets:
        return

    plates = [row for row in adding.plate_rows(session, project.id) if not row.is_removed]
    parts = part_rows(session, project.id)
    requirements = imports.plate_requirements(session, [row.plate_id for row in plates])
    offers = list(requirements.values())
    before = wanted.plates_for_parts(session, parts, offers, project.sets)
    after = wanted.plates_for_parts(session, parts, offers, wish.sets)
    demo = stored.is_demo_project(session, project.id)
    targets: dict[UUID, int] = {}
    for plate in plates:
        plate_id = plate.plate_id
        if wish.plate_id:
            difference = wish.sets - project.sets
        elif len(parts) <= 1:
            difference = max(wish.sets, after.get(plate_id, 0)) - max(
                project.sets, before.get(plate_id, 0)
            )
        else:
            difference = after.get(plate_id, 0) - before.get(plate_id, 0)
        copies = plate.copies + difference
        if copies > MOST_COPIES:
            wish.reason = "One plate needs more than 99 copies. Choose fewer sets."
            return

        started = runs.started_copies(session, project.id, plate_id)
        targets[plate_id] = max(copies, started, 1)

    if (
        delta < 0
        and all(row.copies == targets[row.plate_id] for row in plates)
        and all(runs.started_copies(session, project.id, p.plate_id) >= p.copies for p in plates)
    ):
        raise ConflictError("Every copy has started. Keep the printed copies.")

    def release(ids: list[UUID]) -> None:
        removing.take_out_of_plan(session, OWNER, ids)

    for plate in plates:
        number = targets[plate.plate_id]
        if number == plate.copies:
            continue
        plate.copies = number
        runs.match_copies(
            session,
            plate,
            is_demo=demo,
            before_drop=release,
        )

    project.sets = wish.sets
    project.updated_at = utc_now()
    session.flush()


def piece_id(key: PieceKey) -> UUID:
    """A stable ID for a physical piece even before its first allocation."""
    return uuid5(key.attempt_id, f"{key.revision_id}:{key.number}")


def reuse(
    session: Session, project: ProjectRow, ids: list[UUID] | None, *, basis: str | None = None
) -> list[PieceKey]:
    standing = standing_of(session, project)
    offered = [
        group
        for group in printed_before.pieces_before(session, standing)
        if group.part.is_included
        and standing.kept(group.part.revision_id) == group.revision_id
        and standing.counts(group.revision_id)
    ]
    if basis is not None:
        now = sorted(f"{one.revision_id}:{len(one.pieces)}" for one in offered)
        if basis != ",".join(now):
            raise ConflictError("The free pieces changed. Check them again.", code="pieces_taken")

    available = {piece_id(key): key for group in offered for key in group.pieces}
    selected = list(available) if ids is None else ids
    if not selected or not set(selected) <= available.keys():
        raise ConflictError("These pieces are no longer free for this build.", code="pieces_taken")
    if len(set(selected)) != len(selected):
        raise invalid("piece_ids", "Choose each piece once.")

    keys = [available[one] for one in selected]
    pieces.give_to(session, keys, project.id, PieceReason.PRINTED_BEFORE)
    settle_projects(session, [project.id])
    return keys
