"""Deciding where a read file belongs: model, revision and project.

Anything that is not certain becomes a question on the import record for the owner.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import parts
from filamentry.imports.attaching import (
    QuestionKind,
    attach,
    attach_to_new_model,
    revision_ref,
)
from filamentry.imports.contracts import ImportTargetKind
from filamentry.imports.linking import LinkRules
from filamentry.imports.matching import project_candidates
from filamentry.imports.models import ImportRecord, ProjectObject, SlicerProject
from filamentry.imports.objects import seen_objects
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


def model_projects(session: Session, model_id: UUID) -> list[SlicerProject]:
    statement = (
        select(SlicerProject).where(SlicerProject.model_id == model_id).order_by(SlicerProject.id)
    )

    return list(session.scalars(statement))


def _fingerprint(parsed: ParsedFile) -> str | None:
    return parsed.geometry.fingerprint if parsed.geometry else None


def _file_as_new(session: Session, record: ImportRecord, parsed: ParsedFile) -> None:
    fingerprint = _fingerprint(parsed)

    if fingerprint and not record.keep_separate:
        lookalike = session.scalar(
            select(SlicerProject.id).where(SlicerProject.fingerprint == fingerprint).limit(1)
        )

        # A similar shape alone never merges two designs.
        if lookalike is not None:
            record.question = {"kind": QuestionKind.BELONGS_TO, "model_id": None}
            return

    attach_to_new_model(session, record, parsed)


def _file_on_model(
    session: Session, record: ImportRecord, parsed: ParsedFile, model_id: UUID
) -> None:
    fingerprint = _fingerprint(parsed)
    projects = model_projects(session, model_id)
    same_shape = [project for project in projects if project.fingerprint == fingerprint]

    if fingerprint and same_shape:
        attach(session, record, parsed, model_id, project=same_shape[-1])
        return

    if record.grouped or not fingerprint or not any(p.fingerprint for p in projects):
        attach(session, record, parsed, model_id)
        return

    groups = parts.match_existing(session, model_id, parts.group_objects(seen_objects(parsed)))
    known = [group for group in groups if group.existing_part_id]
    changed = [group for group in groups if group.change is parts.PartChange.CHANGED_SHAPE]

    # Every object we recognise is unchanged: this is a re-slice, perhaps with objects added.
    if known and not changed and all(group.matched_by_shape for group in known):
        fingerprints = [group.fingerprint for group in known]
        project = _project_with_shapes(session, projects, fingerprints)
        attach(session, record, parsed, model_id, project=project)
        return

    part_ids = list(dict.fromkeys(group.existing_part_id for group in changed))
    _ask_new_revision(session, record, parsed, model_id, [p for p in part_ids if p])


def _project_with_shapes(
    session: Session, projects: list[SlicerProject], fingerprints: list[str | None]
) -> SlicerProject:
    """The newest project that holds one of these objects."""
    holding = set(
        session.scalars(
            select(ProjectObject.project_id).where(ProjectObject.fingerprint.in_(fingerprints))
        )
    )

    return next((p for p in reversed(projects) if p.id in holding), projects[-1])


def _ask_new_revision(
    session: Session,
    record: ImportRecord,
    parsed: ParsedFile,
    model_id: UUID,
    changed_part_ids: list[UUID],
) -> None:
    candidates = project_candidates(session, parsed, record.file_name, model_id=model_id)
    projects = model_projects(session, model_id)
    model_parts = library.parts_of(session, model_id)
    project_id = None

    if candidates:
        project_id = candidates[0].project_id
    elif len(projects) == 1:
        project_id = projects[0].id

    if not changed_part_ids and len(model_parts) == 1:
        changed_part_ids = [model_parts[0].part_id]

    record.question = {
        "kind": QuestionKind.NEW_REVISION,
        "model_id": str(model_id),
        # None: nothing but the model says what this file replaces.
        "project_id": str(project_id) if project_id else None,
        "part_ids": [str(part_id) for part_id in changed_part_ids],
    }


def _file_on_revision(
    session: Session, record: ImportRecord, parsed: ParsedFile, revision_id: UUID
) -> None:
    ref = revision_ref(session, revision_id)
    projects = [
        project
        for project in model_projects(session, ref.model_id)
        if project.revision_id == revision_id
    ]
    fingerprint = _fingerprint(parsed)
    known = {project.fingerprint for project in projects if project.fingerprint}

    if fingerprint and known and fingerprint not in known:
        record.question = {
            "kind": QuestionKind.NEW_REVISION,
            "model_id": str(ref.model_id),
            "project_id": str(projects[-1].id),
            "part_ids": [str(ref.part_id)],
        }
        return

    same_shape = [project for project in projects if project.fingerprint == fingerprint]
    attach(
        session,
        record,
        parsed,
        ref.model_id,
        project=same_shape[-1] if fingerprint and same_shape else None,
    )


def _file_slice(session: Session, record: ImportRecord, parsed: ParsedFile) -> None:
    revision_id = None
    model_id: UUID | None

    if record.target_kind == ImportTargetKind.REVISION and record.target_revision_id:
        revision_id = record.target_revision_id
        model_id = revision_ref(session, revision_id).model_id
    else:
        model_id = record.model_id or record.target_model_id

    if model_id is None:
        record.question = {"kind": QuestionKind.BELONGS_TO, "model_id": None}
        return

    projects = model_projects(session, model_id)

    if revision_id is not None:
        projects = [p for p in projects if p.revision_id in (revision_id, None)]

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

    attach(
        session,
        record,
        parsed,
        model_id,
        project=project,
        rules=LinkRules(revision_id=revision_id),
    )
