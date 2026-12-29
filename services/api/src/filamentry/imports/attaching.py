"""Storing what a read file holds under a model: project, objects, plates and slices."""

from collections.abc import Mapping
from enum import StrEnum
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP, OWNER, Actor
from filamentry.core.errors import NotFoundError
from filamentry.core.signals import Provenance
from filamentry.core.text import visible_text
from filamentry.imports import (
    parts,
    plates,
)
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.figure_joining import joining_file, store_plates
from filamentry.imports.grouping import ObjectGroup, group_objects
from filamentry.imports.known_parts import match_existing
from filamentry.imports.linking import (
    LinkRules,
    Links,
    link_groups,
    suggest_answered_part,
)
from filamentry.imports.models import (
    ImportRecord,
    Plate,
    SlicerProject,
)
from filamentry.imports.objects import (
    file_objects,
    object_rows,
    store_objects,
)
from filamentry.imports.open_questions import lock_model_to_file, settle_others
from filamentry.imports.parsing.types import ParsedFile
from filamentry.imports.references import attach_reference
from filamentry.imports.values import file_stem
from filamentry.library import service as library
from filamentry.library.contracts import (
    FileRole,
    GeometryFacts,
    NewModel,
    RevisionRef,
)

# The longest name the library lets the owner save.
_MODEL_NAME_MAX = 300


class QuestionKind(StrEnum):
    BELONGS_TO = "belongs_to"  # which project or model is this file from?
    NEW_REVISION = "new_revision"  # the shape differs: what is it?
    PARTS = "parts"  # which parts do these objects make?


def handed_in_by(record: ImportRecord) -> Actor:
    """Who adds what a file holds: the owner, also when the worker reads the file later.

    Only a file that the app found in the watched folder, and that nobody chose, is the app's.
    """
    return OWNER if record.source == "upload" or record.grouped else APP


def revision_ref(session: Session, revision_id: UUID) -> RevisionRef:
    ref = library.revision_refs(session, [revision_id]).get(revision_id)

    if ref is None:
        raise NotFoundError("This revision does not exist.")

    return ref


def attach(
    session: Session,
    record: ImportRecord,
    parsed: ParsedFile,
    model_id: UUID,
    *,
    project: SlicerProject | None = None,
    plate: Plate | None = None,
    plate_map: Mapping[str, Plate] | None = None,
    rules: LinkRules | None = None,
    actor: Actor = APP,
) -> SlicerProject:
    """Stores what the file holds under this model, in ``project`` when it re-slices one.

    ``plate`` is the plate a plain G-code file was matched to, whatever number it claims.
    ``plate_map``: the same for every plate of the file, by the number that the file gives it.
    """
    lock_model_to_file(session, model_id, record)
    rules = rules or LinkRules(target_revision_id=record.target_revision_id)
    seen = file_objects(parsed, record.file_name)
    project_id = project.id if project else None
    groups = match_existing(session, model_id, group_objects(seen), project_id)
    project_revision_id = project.revision_id if project else None
    links = link_groups(session, actor, model_id, groups, rules, project_revision_id)

    if project is not None and parsed.geometry is None:
        _keep_links(session, project.id, links)

    derived_plate_ids = _plates_known_by_objects(session, project) if project else set()
    revision_id = _file_revision(
        session, actor, model_id, project, rules, links, has_no_meshes=parsed.geometry is None
    )

    model_file_id = attach_reference(
        session, record, model_id, revision_id, actor, is_new_model=rules.is_new_model
    )
    _record_geometry(session, record, parsed)

    if project is None:
        project = _new_project(session, record, parsed, model_id, revision_id, model_file_id)
    else:
        project.revision_id = _moved(session, project.revision_id, rules)

        if parsed.geometry is not None:
            project.fingerprint = parsed.geometry.fingerprint

    record.project_id = project.id
    known_before = {
        key: (row.revision_id, row.fingerprint)
        for key, row in object_rows(session, project.id).items()
    }
    rows = store_objects(session, project.id, seen, links.revision_of_key)
    file = joining_file(
        session,
        record,
        parsed,
        rows,
        rules,
        model_file_id,
        is_same_project_again=project_id is not None,
    )
    store_plates(
        session, project, file, rows, rules, actor, plate, derived_plate_ids, plate_map or {}
    )

    if not links.complete:
        proposed = suggest_answered_part(groups, links)
        record.question = {
            "kind": QuestionKind.PARTS,
            "model_id": str(model_id),
            "parts": parts.proposal(session, model_id, proposed, parsed.plates),
            # Kept for the answer: these are the shapes in this file, not always the best revisions.
            "new_revisions": {
                str(part_id): str(revision_id)
                for part_id, revision_id in links.answered_revisions.items()
            },
            # What was linked when this was asked, to tell later links apart.
            "links": {key: str(linked) for key, linked in links.revision_of_key.items()},
            "earlier_links": {
                key: str(link.revision_id)
                for group in links.open_groups
                for key, link in group.own_links.items()
                if key not in links.revision_of_key
            },
        }

    # An older question has nothing to say anymore about what this file linked or changed.
    decided = {
        key
        for key, (revision_id, fingerprint) in known_before.items()
        if (rows[key].revision_id, rows[key].fingerprint) != (revision_id, fingerprint)
    }
    settle_others(session, project, decided, record)
    _note_parts_not_in_file(session, record, parsed, model_id, groups)

    return project


def _keep_links(session: Session, project_id: UUID, links: Links) -> None:
    """A file without meshes says nothing about shapes, so it moves no object to a revision."""
    if links.answered_revisions:
        return

    for key, row in object_rows(session, project_id).items():
        if row.revision_id is not None and key in links.revision_of_key:
            links.revision_of_key[key] = row.revision_id


def _moved(session: Session, revision_id: UUID | None, rules: LinkRules) -> UUID | None:
    """The revision that replaces this one, or the same one."""
    if revision_id is None:
        return None

    part_id = revision_ref(session, revision_id).part_id

    return rules.new_revisions.get(part_id, revision_id)


def _file_revision(
    session: Session,
    actor: Actor,
    model_id: UUID,
    project: SlicerProject | None,
    rules: LinkRules,
    links: Links,
    *,
    has_no_meshes: bool,
) -> UUID | None:
    """The revision the file as a whole belongs to; None when it covers several parts."""
    linked = set(links.revision_of_key.values())
    only = rules.only_revision

    if only is not None and links.complete and linked <= {only}:
        return only

    if len(library.parts_of(session, model_id)) != 1 or not links.complete:
        return None

    # A file without meshes, given to a revision: the objects of the plate's project are those of
    # the revision that the project was made for, and don't say where this file goes.
    if has_no_meshes and rules.target_revision_id is not None:
        return rules.target_revision_id

    if len(linked) == 1:
        return linked.pop()

    if rules.new_revisions:
        return next(iter(rules.new_revisions.values()))

    if project is not None:
        return project.revision_id

    return parts.single_part_revision(session, actor, model_id)


def _note_parts_not_in_file(
    session: Session,
    record: ImportRecord,
    parsed: ParsedFile,
    model_id: UUID,
    groups: list[ObjectGroup],
) -> None:
    """A difference worth showing for a later import. It removes nothing."""
    if parsed.geometry is None or not groups or record.target_revision_id is not None:
        return

    found = {group.existing_part_id for group in groups}
    absent = [
        str(part.part_id)
        for part in library.parts_of(session, model_id)
        if part.name and part.part_id not in found
    ]
    # A first import adds nothing to compare with: none of its parts exist yet.
    record.parts_not_in_file = absent if found - {None} else None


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


def _plates_known_by_objects(session: Session, project: SlicerProject) -> set[UUID]:
    """Plates whose contents come from linked objects, not from what the owner entered."""
    linked = {key for key, row in object_rows(session, project.id).items() if row.revision_id}

    return {
        plate.id
        for plate in plates.project_plates(session, project.id)
        if linked & set(plate.objects)
    }


def attach_to_new_model(
    session: Session,
    record: ImportRecord,
    parsed: ParsedFile | None,
    actor: Actor = APP,
    *,
    collection: str | None = None,
) -> None:
    title = visible_text(parsed.metadata.get("title")) if parsed else None
    name = record.new_model_name or title or file_stem(record.file_name)
    new = NewModel(
        name=name[:_MODEL_NAME_MAX],
        file_name=record.file_name,
        collections=(collection,) if collection else (),
    )
    created = library.create_model(session, actor, new)
    record.model_id = created.model_id
    record.starts_model = True

    if parsed is None:
        attach_reference(session, record, created.model_id, None, actor, is_new_model=True)
    else:
        rules = LinkRules(target_revision_id=record.target_revision_id, is_new_model=True)
        attach(session, record, parsed, created.model_id, rules=rules, actor=actor)


def finish_record(session: Session, record: ImportRecord, actor: Actor = APP) -> None:
    """Marks a record read and attaches what was waiting for its model."""
    record.status = ImportStatus.DONE

    if record.model_id is not None:
        attach_waiting(session, record.batch_id, record.model_id, actor)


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


def _record_geometry(session: Session, record: ImportRecord, parsed: ParsedFile) -> None:
    geometry = parsed.geometry

    if geometry is None:
        return

    library.record_geometry(
        session,
        record.stored_file_id,
        GeometryFacts(
            size_x=geometry.size_x,
            size_y=geometry.size_y,
            size_z=geometry.size_z,
            unit=geometry.unit,
            unit_provenance=Provenance.SLICER if geometry.unit else None,
            triangle_count=geometry.triangle_count,
            component_count=len(geometry.component_names) or None,
        ),
    )
