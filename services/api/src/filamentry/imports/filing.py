"""Putting a read file in its place: model, revision, project, plates, slices and estimates.

Anything that is not certain becomes a question on the import record for the owner.
"""

from enum import StrEnum
from uuid import UUID

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityEvent, Actor
from filamentry.core.errors import NotFoundError
from filamentry.core.signals import Provenance
from filamentry.imports import parts, plates
from filamentry.imports.contracts import ImportStatus, ImportTargetKind, PlateContent
from filamentry.imports.matching import project_candidates
from filamentry.imports.models import (
    ImportRecord,
    PlateContentRow,
    SlicerProject,
    WatchedFile,
)
from filamentry.imports.parsing.types import ImportKind, ParsedFile
from filamentry.imports.tags import suggest_tags
from filamentry.imports.values import file_stem
from filamentry.library import service as library
from filamentry.library.contracts import (
    FileRole,
    GeometryFacts,
    NewModel,
    NewModelFile,
    RevisionRef,
)


class QuestionKind(StrEnum):
    BELONGS_TO = "belongs_to"  # which project or model is this file from?
    NEW_REVISION = "new_revision"  # the shape differs: what is it?
    PARTS = "parts"  # which parts do these objects make?


def is_slice_only(parsed: ParsedFile) -> bool:
    """A sliced export or G-code without meshes: figures for a project kept elsewhere."""
    return parsed.geometry is None and parsed.kind in (ImportKind.SLICED_EXPORT, ImportKind.GCODE)


def file_parsed(session: Session, record: ImportRecord, parsed: ParsedFile) -> None:
    if is_slice_only(parsed):
        _file_slice(session, record, parsed)
    else:
        _file_model(session, record, parsed)


def revision_ref(session: Session, revision_id: UUID) -> RevisionRef:
    ref = library.revision_refs(session, [revision_id]).get(revision_id)

    if ref is None:
        raise NotFoundError("This revision does not exist.")

    return ref


def model_projects(session: Session, model_id: UUID) -> list[SlicerProject]:
    statement = (
        select(SlicerProject).where(SlicerProject.model_id == model_id).order_by(SlicerProject.id)
    )

    return list(session.scalars(statement))


def _file_model(session: Session, record: ImportRecord, parsed: ParsedFile) -> None:
    fingerprint = parsed.geometry.fingerprint if parsed.geometry else None

    if record.target_kind == ImportTargetKind.REVISION and record.target_revision_id:
        _file_model_on_revision(session, record, parsed, record.target_revision_id)
        return

    model_id = record.model_id or record.target_model_id

    if model_id is not None:
        projects = model_projects(session, model_id)
        same_shape = [project for project in projects if project.fingerprint == fingerprint]

        if fingerprint and same_shape:
            attach(session, record, parsed, model_id, project=same_shape[-1])
        elif record.grouped or not fingerprint or not any(p.fingerprint for p in projects):
            attach(session, record, parsed, model_id)
        else:
            _ask_new_revision(session, record, parsed, model_id)

        return

    if fingerprint and not record.keep_separate:
        lookalike = session.scalar(
            select(SlicerProject.id).where(SlicerProject.fingerprint == fingerprint).limit(1)
        )

        # A similar shape alone never merges two designs.
        if lookalike is not None:
            record.question = {"kind": QuestionKind.BELONGS_TO, "model_id": None}
            return

    attach_to_new_model(session, record, parsed)


def _file_model_on_revision(
    session: Session, record: ImportRecord, parsed: ParsedFile, revision_id: UUID
) -> None:
    ref = revision_ref(session, revision_id)
    projects = [
        project
        for project in model_projects(session, ref.model_id)
        if project.revision_id == revision_id
    ]
    fingerprint = parsed.geometry.fingerprint if parsed.geometry else None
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
        revision_id=revision_id,
        project=same_shape[-1] if fingerprint and same_shape else None,
    )


def _ask_new_revision(
    session: Session, record: ImportRecord, parsed: ParsedFile, model_id: UUID
) -> None:
    candidates = project_candidates(session, parsed, record.file_name, model_id=model_id)
    model_parts = library.parts_of(session, model_id)
    record.question = {
        "kind": QuestionKind.NEW_REVISION,
        "model_id": str(model_id),
        # None: nothing but the model says what this file replaces.
        "project_id": str(candidates[0].project_id) if candidates else None,
        "part_ids": [str(model_parts[0].part_id)] if len(model_parts) == 1 else [],
    }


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

    candidates = project_candidates(session, parsed, record.file_name, model_id=model_id)
    candidates = [c for c in candidates if c.project_id in {p.id for p in projects}]
    clear_winner = candidates and (
        len(candidates) == 1 or candidates[0].score > candidates[1].score
    )

    if clear_winner:
        project = session.get_one(SlicerProject, candidates[0].project_id)
    elif len(projects) == 1:
        project = projects[0]
    elif projects:
        record.question = {"kind": QuestionKind.BELONGS_TO, "model_id": str(model_id)}
        return
    else:
        project = None

    attach(session, record, parsed, model_id, revision_id=revision_id, project=project)


def attach_to_new_model(
    session: Session, record: ImportRecord, parsed: ParsedFile | None, actor: Actor = APP
) -> None:
    title = parsed.metadata.get("title") if parsed else None
    created = library.create_model(
        session,
        actor,
        NewModel(name=record.new_model_name or title or file_stem(record.file_name)),
    )
    record.model_id = created.model_id

    if parsed is None:
        attach_reference(session, record, created.model_id, None, actor)
        return

    revision_id = None

    if len(parts.group_objects(parsed)) <= 1:
        revision_id = parts.add_first_revision(session, actor, created.part_id)

    attach(
        session,
        record,
        parsed,
        created.model_id,
        revision_id=revision_id,
        actor=actor,
        new_model=True,
    )


def attach_reference(
    session: Session,
    record: ImportRecord,
    model_id: UUID,
    revision_id: UUID | None,
    actor: Actor = APP,
) -> UUID:
    """The record's own library reference to the bytes, made once."""
    record.model_id = model_id

    if record.model_file_id is None:
        record.revision_id = revision_id
        record.model_file_id = library.attach_file(
            session,
            actor,
            NewModelFile(
                model_id=model_id,
                revision_id=revision_id,
                stored_file_id=record.stored_file_id,
                display_name=record.file_name,
                role=FileRole(record.role),
                watched_path=record.watched_path,
            ),
        )
        _remember_watched(session, record)

    return record.model_file_id


def _remember_watched(session: Session, record: ImportRecord) -> None:
    if record.watched_path is not None:
        session.execute(
            update(WatchedFile)
            .where(WatchedFile.path == record.watched_path)
            .values(model_id=record.model_id, model_file_id=record.model_file_id)
        )


def attach(
    session: Session,
    record: ImportRecord,
    parsed: ParsedFile,
    model_id: UUID,
    *,
    revision_id: UUID | None = None,
    project: SlicerProject | None = None,
    actor: Actor = APP,
    new_model: bool = False,
) -> SlicerProject:
    """Stores what the file holds under this model, in ``project`` when it re-slices one."""
    groups = parts.group_objects(parsed)
    needs_parts = project is None and len(groups) > 1 and record.target_revision_id is None

    if project is not None:
        revision_id = revision_id or project.revision_id
    elif needs_parts:
        revision_id = None
    elif revision_id is None and not new_model:
        revision_id = parts.single_part_revision(session, actor, model_id)

    model_file_id = attach_reference(session, record, model_id, revision_id, actor)
    _record_geometry(session, record, parsed)

    if project is None:
        project = _new_project(session, record, parsed, model_id, revision_id, model_file_id)
    elif parsed.geometry is not None:
        project.fingerprint = parsed.geometry.fingerprint

    record.project_id = project.id
    _store_plates(session, record, parsed, project, revision_id, model_file_id)

    if needs_parts:
        record.question = {
            "kind": QuestionKind.PARTS,
            "model_id": str(model_id),
            "parts": parts.propose_parts(session, model_id, groups),
        }

    suggest_tags(session, model_id, parsed.geometry)

    return project


def _new_project(
    session: Session,
    record: ImportRecord,
    parsed: ParsedFile,
    model_id: UUID,
    revision_id: UUID | None,
    model_file_id: UUID,
) -> SlicerProject:
    project = SlicerProject(
        model_id=model_id,
        revision_id=revision_id,
        model_file_id=model_file_id,
        stored_file_id=record.stored_file_id,
        display_name=record.file_name,
        fingerprint=parsed.geometry.fingerprint if parsed.geometry else None,
        printer_model=parsed.printer_model,
        nozzle_mm=parsed.nozzle_mm,
        bed_type=parsed.bed_type,
        layer_height_mm=parsed.layer_height_mm,
        authoring_tool=parsed.authoring_tool,
    )
    session.add(project)
    session.flush()

    return project


def _store_plates(
    session: Session,
    record: ImportRecord,
    parsed: ParsedFile,
    project: SlicerProject,
    revision_id: UUID | None,
    model_file_id: UUID,
) -> None:
    for parsed_plate in parsed.plates:
        plate, _ = plates.find_or_create_plate(session, project, parsed_plate)
        has_contents = session.scalar(
            select(PlateContentRow.plate_id).where(PlateContentRow.plate_id == plate.id).limit(1)
        )
        copies = len(parsed_plate.object_names)

        # ASSUMPTION(plate-copies): a slice uploaded to one revision, without object names,
        # prints one copy of it.
        if not copies and record.target_revision_id is not None:
            copies = 1

        if revision_id is not None and has_contents is None and copies:
            plates.set_contents(session, plate.id, [PlateContent(revision_id, copies)])
            plate.unassigned_objects = []

        plates.apply_slice_data(
            session,
            parsed,
            parsed_plate,
            plate,
            model_file_id=model_file_id,
            stored_file_id=record.stored_file_id,
        )


def mark_shape_changed(session: Session, project_id: UUID) -> None:
    """Estimates of the older shape stay visible but stale until something newer replaces them."""
    for plate in plates.project_plates(session, project_id):
        plates.mark_stale(session, plate.id, "The shape changed since this estimate.")


def replace_revisions(session: Session, project_id: UUID, replacements: dict[UUID, UUID]) -> None:
    """Points the project and its plates at newer revisions of the changed parts."""
    project = session.get_one(SlicerProject, project_id)

    if project.revision_id in replacements:
        project.revision_id = replacements[project.revision_id]

    for plate in plates.project_plates(session, project_id):
        contents = [
            PlateContent(replacements.get(content.revision_id, content.revision_id), content.copies)
            for content in plates.contents_of(session, plate.id)
        ]
        plates.set_contents(session, plate.id, contents)


def finish_record(session: Session, record: ImportRecord, actor: Actor = APP) -> None:
    """Marks a record read, attaches what was waiting for its model and records history."""
    record.status = ImportStatus.DONE

    if record.model_id is None:
        return

    attach_waiting(session, record.batch_id, record.model_id, actor)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="file.imported",
            target_type="model",
            target_id=record.model_id,
            target_label=record.file_name,
            summary=f"Imported “{record.file_name}”",
            source=Provenance.SLICER if record.role == FileRole.MODEL else None,
            dedupe_key=f"imports:imported:{record.id}",
        ),
    )


def attach_waiting(session: Session, batch_id: UUID, model_id: UUID, actor: Actor = APP) -> None:
    """Images and notes dropped together with a model file join it once its model exists."""
    waiting = session.scalars(
        select(ImportRecord).where(
            ImportRecord.batch_id == batch_id,
            ImportRecord.status == ImportStatus.QUEUED,
            ImportRecord.role != FileRole.MODEL,
            or_(ImportRecord.model_id.is_(None), ImportRecord.model_id == model_id),
        )
    )

    for record in list(waiting):
        attach_reference(session, record, model_id, record.target_revision_id, actor)
        finish_record(session, record, actor)


def geometry_facts(parsed: ParsedFile) -> GeometryFacts | None:
    geometry = parsed.geometry

    if geometry is None:
        return None

    return GeometryFacts(
        size_x=geometry.size_x,
        size_y=geometry.size_y,
        size_z=geometry.size_z,
        unit=geometry.unit,
        unit_provenance=Provenance.SLICER if geometry.unit else None,
        triangle_count=geometry.triangle_count,
        component_count=len(geometry.component_names) or None,
    )


def _record_geometry(session: Session, record: ImportRecord, parsed: ParsedFile) -> None:
    if facts := geometry_facts(parsed):
        library.record_geometry(session, record.stored_file_id, facts)
