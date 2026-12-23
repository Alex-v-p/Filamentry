"""Deciding where a read file belongs: model, revision and project.

Anything that is not certain becomes a question on the import record for the owner.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP, Actor
from filamentry.imports import parts, plate_choice, plates, reslice
from filamentry.imports.attaching import (
    QuestionKind,
    attach,
    attach_to_new_model,
    revision_ref,
)
from filamentry.imports.contracts import ImportTargetKind
from filamentry.imports.grouping import PartChange, group_objects
from filamentry.imports.known_parts import (
    holds_newer_revision,
    linked_objects,
    match_existing,
)
from filamentry.imports.linking import LinkRules
from filamentry.imports.matching import project_candidates
from filamentry.imports.models import ImportRecord, Plate, SlicerProject
from filamentry.imports.objects import file_objects
from filamentry.imports.parsing.types import ImportKind, ParsedFile
from filamentry.library import service as library


def is_slice_only(parsed: ParsedFile) -> bool:
    """A sliced export or G-code without meshes: figures for a project kept elsewhere."""
    return parsed.geometry is None and parsed.kind in (ImportKind.SLICED_EXPORT, ImportKind.GCODE)


def file_parsed(session: Session, record: ImportRecord, parsed: ParsedFile) -> None:
    if is_slice_only(parsed):
        _file_slice(session, record, parsed)
    elif record.target_kind == ImportTargetKind.REVISION and record.target_revision_id:
        _file_on_revision(session, record, parsed, record.target_revision_id)
    elif model_id := record.model_id or record.target_model_id:
        _file_on_model(session, record, parsed, model_id)
    else:
        _file_as_new(session, record, parsed)


def file_into_model(
    session: Session,
    record: ImportRecord,
    parsed: ParsedFile,
    model_id: UUID,
    actor: Actor,
    chosen: SlicerProject | None = None,
) -> None:
    """After the owner named the model (or project): the same rules as for a targeted upload."""
    if is_slice_only(parsed):
        _file_slice(session, record, parsed, model_id=model_id, chosen=chosen, actor=actor)
    else:
        _file_on_model(session, record, parsed, model_id, chosen=chosen, actor=actor)


def model_projects(session: Session, model_id: UUID) -> list[SlicerProject]:
    statement = (
        select(SlicerProject).where(SlicerProject.model_id == model_id).order_by(SlicerProject.id)
    )

    return list(session.scalars(statement))


def went_on_since(session: Session, project: SlicerProject, record: ImportRecord) -> bool:
    """Whether a file with shapes that was uploaded after this one already changed the project.

    An older file then stands beside it: a late answer takes nothing back. IDs rise with time.
    """
    later_records = session.scalars(
        select(ImportRecord).where(
            ImportRecord.project_id == project.id,
            ImportRecord.id > record.id,
            ImportRecord.found.is_not(None),
        )
    )

    return any((later.found or {}).get("geometry") is not None for later in later_records)


def _fingerprint(parsed: ParsedFile) -> str | None:
    return parsed.geometry.fingerprint if parsed.geometry else None


def _file_as_new(session: Session, record: ImportRecord, parsed: ParsedFile) -> None:
    fingerprint = _fingerprint(parsed)

    if fingerprint and not record.keep_separate:
        lookalike = session.scalar(
            select(SlicerProject.id)
            .where(SlicerProject.fingerprint == fingerprint)
            .order_by(SlicerProject.id.desc())
            .limit(1)
        )

        # A similar shape alone never merges two designs.
        if lookalike is not None:
            record.question = {
                "kind": QuestionKind.BELONGS_TO,
                "model_id": None,
                "project_id": str(lookalike),
            }
            return

    attach_to_new_model(session, record, parsed)


def _file_on_model(
    session: Session,
    record: ImportRecord,
    parsed: ParsedFile,
    model_id: UUID,
    *,
    chosen: SlicerProject | None = None,
    actor: Actor = APP,
) -> None:
    fingerprint = _fingerprint(parsed)
    projects = model_projects(session, model_id)
    pool = [
        project
        for project in ([chosen] if chosen else projects)
        if not went_on_since(session, project, record)
    ]
    same_shape = [project for project in pool if project.fingerprint == fingerprint]

    if fingerprint and same_shape:
        attach(session, record, parsed, model_id, project=same_shape[-1], actor=actor)
        return

    # None: the file becomes a further project of the model and replaces no plate.
    project = reslice.newest_version(session, pool, parsed, record.file_name)

    if record.grouped or not fingerprint or not any(p.fingerprint for p in projects):
        rules = LinkRules(
            target_revision_id=record.target_revision_id, ask_unmatched=record.grouped
        )
        attach(session, record, parsed, model_id, project=project, rules=rules, actor=actor)
        return

    groups = match_existing(
        session,
        model_id,
        group_objects(file_objects(parsed, record.file_name)),
        project.id if project else None,
    )
    known = [group for group in groups if group.existing_part_id]
    changed = [group for group in groups if group.change is PartChange.CHANGED_SHAPE]

    # Every object we recognise is unchanged: a re-slice or a smaller project of known parts.
    if known and not changed and all(group.matched_by_shape for group in known):
        attach(session, record, parsed, model_id, project=project, actor=actor)
        return

    part_ids = list(dict.fromkeys(group.existing_part_id for group in changed))
    _ask_new_revision(session, record, model_id, [p for p in part_ids if p], project)


def _ask_new_revision(
    session: Session,
    record: ImportRecord,
    model_id: UUID,
    changed_part_ids: list[UUID],
    project: SlicerProject | None,
) -> None:
    model_parts = library.parts_of(session, model_id)
    only_part = model_parts[0] if len(model_parts) == 1 else None

    if not changed_part_ids and only_part:
        changed_part_ids = [only_part.part_id]

    # A second part needs the first one named, so a name is suggested with the question.
    first_part_name = (
        parts.suggested_first_part_name(session, model_id, only_part.part_id)
        if only_part and only_part.name is None
        else None
    )
    record.question = {
        "kind": QuestionKind.NEW_REVISION,
        "model_id": str(model_id),
        # None: nothing but the model says what this file replaces.
        "project_id": str(project.id) if project else None,
        "part_ids": [str(part_id) for part_id in changed_part_ids],
        "first_part_name": first_part_name,
    }


def _file_on_revision(
    session: Session, record: ImportRecord, parsed: ParsedFile, revision_id: UUID
) -> None:
    ref = revision_ref(session, revision_id)
    projects = model_projects(session, ref.model_id)
    own_projects = [project for project in projects if project.revision_id == revision_id]
    fingerprint = _fingerprint(parsed)
    # A multi-part project has no revision of its own; its objects say what this one looks like.
    known = {project.fingerprint for project in own_projects if project.fingerprint}
    known |= {
        row.fingerprint
        for row in linked_objects(session, ref.model_id)
        if row.revision_id == revision_id and row.fingerprint
    }
    incoming = {entry.fingerprint for entry in parsed.objects if entry.fingerprint}

    if fingerprint:
        incoming.add(fingerprint)

    if fingerprint and known and not known & incoming:
        version = reslice.newest_version(session, own_projects, parsed, record.file_name)
        _ask_new_revision(session, record, ref.model_id, [ref.part_id], version)
        return

    same_shape = [project for project in own_projects if project.fingerprint == fingerprint]
    attach(
        session,
        record,
        parsed,
        ref.model_id,
        project=same_shape[-1] if fingerprint and same_shape else None,
    )


def _file_slice(
    session: Session,
    record: ImportRecord,
    parsed: ParsedFile,
    *,
    model_id: UUID | None = None,
    chosen: SlicerProject | None = None,
    actor: Actor = APP,
) -> None:
    revision_id = None

    if record.target_kind == ImportTargetKind.REVISION and record.target_revision_id:
        revision_id = record.target_revision_id
        model_id = revision_ref(session, revision_id).model_id
    else:
        model_id = model_id or record.model_id or record.target_model_id

    if model_id is None:
        record.question = {"kind": QuestionKind.BELONGS_TO, "model_id": None}
        return

    rules = LinkRules(target_revision_id=revision_id)

    is_unplaced = plate_choice.is_unplaced_gcode(parsed)

    if is_unplaced:
        choices = plate_choice.plates_to_choose(
            session, model_id, revision_id, chosen.id if chosen else None
        )

        if choices and not plate_choice.is_certain(session, model_id, revision_id, choices):
            record.question = {
                "kind": QuestionKind.BELONGS_TO,
                "model_id": str(model_id),
                **plate_choice.plate_question(parsed.plates[0], record.file_name, choices),
            }
            return

        if choices:
            plate = session.get_one(Plate, choices[0].plate_id)
            project = session.get_one(SlicerProject, plate.project_id) if plate.project_id else None
            attach(
                session,
                record,
                parsed,
                model_id,
                project=project,
                plate=plate,
                rules=rules,
                actor=actor,
            )
            return

    projects = [chosen] if chosen else model_projects(session, model_id)

    if revision_id is not None and chosen is None:
        projects = [
            p
            for p in projects
            if p.revision_id in (revision_id, None)
            and not holds_newer_revision(session, p, revision_id)
        ]

    # From here on a plate is found by its number. Where that number would lead to a plate that
    # prints something else, the slice is stored as a further project instead.
    if is_unplaced:
        projects = [p for p in projects if not plates.project_plates(session, p.id)]
    elif chosen is None:
        projects = [
            p for p in projects if not reslice.contradicts(session, p, parsed, record.file_name)
        ]

    project_ids = {project.id for project in projects}
    candidates = [
        candidate
        for candidate in project_candidates(session, parsed, record.file_name, model_id=model_id)
        if candidate.project_id in project_ids
    ]
    has_clear_winner = bool(candidates) and (
        len(candidates) == 1 or candidates[0].score > candidates[1].score
    )

    if has_clear_winner:
        project = session.get_one(SlicerProject, candidates[0].project_id)
    elif len(projects) == 1:
        project = projects[0]
    elif projects:
        record.question = {"kind": QuestionKind.BELONGS_TO, "model_id": str(model_id)}
        return
    else:
        project = None

    attach(session, record, parsed, model_id, project=project, rules=rules, actor=actor)
