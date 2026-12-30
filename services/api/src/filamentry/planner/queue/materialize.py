"""Turn only identified work into project rows. Never reserve or replace a slice here."""

from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.core.errors import InvalidInputError, Issue, NotFoundError
from filamentry.imports import service as imports
from filamentry.imports.contracts import PlateRequirement
from filamentry.library import service as library
from filamentry.library.contracts import PartInfo, PartKind
from filamentry.planner.builds import adding, answers, runs, stored, wanted
from filamentry.planner.builds.part_choice import part_rows
from filamentry.planner.items import MOST_COPIES
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, ProjectRow, QueueRow
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind


def invalid(field: str, message: str) -> InvalidInputError:
    return InvalidInputError(message, issues=[Issue(code="queue", field=field, message=message)])


def check_quantity(sets: int) -> None:
    if sets > 2**63 - 1:
        raise invalid("sets", "Enter fewer than 9,223,372,036,854,775,808 sets.")


def choose(
    session: Session, wish: QueueRow, parts: Sequence[PartInfo], plates: Sequence[PlateRequirement]
) -> None:
    """Resolve and validate the scope once. Never infer a different revision on a later refresh."""
    selected = wish.part_id
    if selected and selected not in {part.part_id for part in parts}:
        raise invalid("part_id", "Choose a part of this model.")

    if wish.revision_id:
        ref = library.revision_refs(session, [wish.revision_id]).get(wish.revision_id)
        if (
            not ref
            or ref.is_deleted
            or ref.model_id != wish.model_id
            or (selected and ref.part_id != selected)
        ):
            raise invalid("revision_id", "Choose a revision of this part.")
        selected = ref.part_id

    on_plate: dict[UUID, UUID] = {}
    if wish.plate_ids:
        picked = [one for one in plates if str(one.plate_id) in wish.plate_ids]
        if len(picked) != len(wish.plate_ids):
            raise invalid("plate_ids", "Choose plates of this model.")
        refs = library.revision_refs(
            session, [content.revision_id for one in picked for content in one.contents]
        )
        for item in refs.values():
            if (
                item.model_id == wish.model_id
                and on_plate.setdefault(item.part_id, item.revision_id) != item.revision_id
            ):
                raise invalid("plate_ids", "Choose one revision of each part.")
        if selected and (
            selected not in on_plate
            or (wish.revision_id and on_plate[selected] != wish.revision_id)
        ):
            raise invalid("plate_ids", "Check the selected revision.")
    if wish.plate_id:
        plate = next((one for one in plates if one.plate_id == wish.plate_id), None)
        if plate is None:
            raise invalid("plate_id", "Choose a plate of this model.")

        refs = library.revision_refs(session, [one.revision_id for one in plate.contents])
        on_plate = {
            ref.part_id: ref.revision_id for ref in refs.values() if ref.model_id == wish.model_id
        }
        if selected and (
            selected not in on_plate
            or (wish.revision_id and on_plate[selected] != wish.revision_id)
        ):
            raise invalid("plate_id", "This plate doesn’t hold the chosen part and revision.")

    revisions: dict[str, str | None] = {}
    for part in parts:
        if wish.plate_ids:
            include = part.part_id in on_plate
        elif selected:
            include = selected == part.part_id
        elif wish.plate_id:
            include = part.part_id in on_plate
        else:
            include = part.kind != PartKind.OPTIONAL

        if include:
            revision = on_plate.get(part.part_id) or wish.revision_id
            if revision is None and part.best_revision:
                revision = part.best_revision.revision_id
            revisions[str(part.part_id)] = str(revision) if revision else None

    wish.revisions = revisions


def materialize(
    session: Session, wish: QueueRow, project: ProjectRow | None, *, initial: bool = False
) -> ProjectRow | None:
    models = library.model_summaries(session, [wish.model_id])
    if not models:
        if initial:
            raise NotFoundError("This model no longer exists.")
        wish.reason = "This model is missing."
        return project

    model = models[0]
    parts = library.parts_of(session, wish.model_id)
    plates = imports.plates_for_model(session, wish.model_id)
    if initial:
        choose(session, wish, parts, plates)

    pinned = dict(wish.revisions)
    if project and not wish.reason:
        wish.sets = project.sets
    for part in parts:
        key = str(part.part_id)
        if key in pinned and pinned[key] is None and part.best_revision:
            pinned[key] = str(part.best_revision.revision_id)
    wish.revisions = pinned
    if project and wish.sets != project.sets and wish.reason:
        return project

    reason = None

    if model.archived_at is not None:
        reason = "Put this model back in the library."
    elif wish.sets > MOST_COPIES:
        reason = f"{wish.sets} sets requested. One build can hold up to 99 sets."
    elif project is None:
        count = session.scalar(
            select(func.count())
            .select_from(ProjectRow)
            .where(ProjectRow.model_id == wish.model_id, ProjectRow.state == stored.OPEN)
        )
        if (count or 0) >= adding.MOST_OPEN_BUILDS:
            reason = "Finish or stop one of the 9 open builds first."

    if reason:
        wish.reason = reason
        return project

    # An existing project keeps its plates. Only previously uncovered parts can add plates.
    pending = set(wish.missing if project else pinned)
    if not project and not (wish.part_id or wish.revision_id or wish.plate_id or wish.plate_ids):
        pending.intersection_update(
            str(part.part_id) for part in parts if part.kind != PartKind.OPTIONAL
        )
    chosen = _parts(session, wish, parts)
    valid = _matching(session, wish, plates)
    if project:
        known = {row.plate_id for row in adding.plate_rows(session, project.id)}
        valid = [one for one in valid if one.plate_id not in known]
    needed = [row for row in chosen if str(row.part_id) in pending]
    if wish.plate_id or wish.plate_ids:
        copies = {one.plate_id: wish.sets for one in valid}
    elif len(parts) == 1 and needed:
        copies = {one.plate_id: wish.sets for one in valid}
        for plate_id, number in wanted.plates_for_parts(session, needed, valid, wish.sets).items():
            copies[plate_id] = max(number, copies[plate_id])
    else:
        copies = wanted.plates_for_parts(session, needed, valid, wish.sets)

    if any(number > MOST_COPIES for number in copies.values()):
        wish.reason = "One plate needs more than 99 copies. Choose fewer sets."
        return project

    on_plate = wanted.parts_on(session, valid)
    covered = {str(part) for plate_id in copies for part in on_plate[plate_id]}
    wish.missing = sorted(pending - covered)
    if not copies and not project:
        wish.reason = (
            "Needs a file."
            if not model.standing.has_file and not plates
            else "Needs a plate for the chosen revision."
        )
        return None

    wish.reason = None
    if project is None:
        project = ProjectRow(id=wish.id, model_id=wish.model_id, sets=wish.sets)
        session.add(project)
        session.flush()
        demo = model.is_demo and printer.source_state(session).kind == SourceKind.DEMO
    else:
        demo = stored.is_demo_project(session, project.id)

    existing = {row.part_id for row in part_rows(session, project.id)}
    session.add_all(row for row in chosen if row.part_id not in existing)
    session.flush()
    if len(parts) > 1:
        answers.begin_project(
            session,
            project.id,
            {row.revision_id for row in chosen},
            stored.clock_of(session, is_demo=demo),
        )

    rows = adding.plate_rows(session, project.id)
    position = max((row.position for row in rows), default=0)
    kinds = {part.part_id: part.kind for part in parts}
    for plate in valid:
        if plate.plate_id not in copies:
            continue
        position += 1
        row = ProjectPlateRow(
            project_id=project.id,
            plate_id=plate.plate_id,
            copies=copies[plate.plate_id],
            position=position,
            is_optional=wanted.is_optional_plate(on_plate[plate.plate_id], kinds),
        )
        session.add(row)
        session.flush()
        runs.match_copies(session, row, is_demo=demo)

    if len(parts) > 1 and copies:
        all_plates = imports.plate_requirements(session, [row.plate_id for row in rows])
        on_plate.update(wanted.parts_on(session, all_plates.values()))
        adding.add_first_checks(session, project.id, on_plate, kinds)

    return project


def _parts(session: Session, wish: QueueRow, parts: Sequence[PartInfo]) -> list[ProjectPartRow]:
    refs = library.revision_refs(session, [UUID(one) for one in wish.revisions.values() if one])
    chosen = []
    for part in parts:
        key = str(part.part_id)
        revision = wish.revisions.get(key)
        ref = refs.get(UUID(revision)) if revision else part.best_revision
        if ref is None or ref.is_deleted:
            continue
        row = adding.new_part(wish.id, replace(part, best_revision=ref), None)
        row.is_included = key in wish.revisions
        chosen.append(row)

    return chosen


def _matching(
    session: Session, wish: QueueRow, plates: Sequence[PlateRequirement]
) -> list[PlateRequirement]:
    if wish.plate_ids:
        return [one for one in plates if str(one.plate_id) in wish.plate_ids]
    if wish.plate_id:
        return [one for one in plates if one.plate_id == wish.plate_id]

    refs = library.revision_refs(
        session, sorted({item.revision_id for plate in plates for item in plate.contents})
    )
    return [
        plate
        for plate in plates
        if all(
            item.revision_id in refs
            and not refs[item.revision_id].is_deleted
            and wish.revisions.get(str(refs[item.revision_id].part_id), str(item.revision_id))
            == str(item.revision_id)
            for item in plate.contents
        )
    ]
