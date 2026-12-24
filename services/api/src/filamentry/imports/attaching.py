"""Storing what a read file holds under a model: reference, project, objects, plates and slices."""

from collections.abc import Mapping
from enum import StrEnum
from uuid import UUID

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP, OWNER, Actor
from filamentry.core.errors import NotFoundError
from filamentry.core.signals import Provenance
from filamentry.core.text import visible_text
from filamentry.imports import history_changes, parts, plates
from filamentry.imports.contracts import ImportStatus, PlateContent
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
    ProjectObject,
    SlicerProject,
    WatchedFile,
)
from filamentry.imports.objects import (
    file_objects,
    object_rows,
    objects_on_plate,
    refresh_plate,
    store_objects,
)
from filamentry.imports.open_questions import lock_questions, settle_others
from filamentry.imports.parsing.types import ParsedFile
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
    rules: LinkRules | None = None,
    actor: Actor = APP,
) -> SlicerProject:
    """Stores what the file holds under this model, in ``project`` when it re-slices one.

    ``plate`` is the plate a plain G-code file was matched to, whatever number it claims.
    """
    lock_questions(session, model_id, record)
    rules = rules or LinkRules(target_revision_id=record.target_revision_id)
    seen = file_objects(parsed, record.file_name)
    project_id = project.id if project else None
    groups = match_existing(session, model_id, group_objects(seen), project_id)
    project_revision_id = project.revision_id if project else None
    links = link_groups(session, actor, model_id, groups, rules, project_revision_id)

    if project is not None and parsed.geometry is None:
        _keep_links(session, project.id, links)

    derived_plate_ids = _plates_known_by_objects(session, project) if project else set()
    revision_id = _file_revision(session, actor, model_id, project, rules, links)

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
    _store_plates(
        session, record, parsed, project, rows, rules, model_file_id, plate, derived_plate_ids
    )

    if not links.complete:
        proposed = suggest_answered_part(groups, links)
        record.question = {
            "kind": QuestionKind.PARTS,
            "model_id": str(model_id),
            "parts": parts.proposal(session, model_id, proposed),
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
    suggest_tags(session, model_id, parsed.geometry)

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
) -> UUID | None:
    """The revision the file as a whole belongs to; None when it covers several parts."""
    linked = set(links.revision_of_key.values())
    only = rules.only_revision

    if only is not None and links.complete and linked <= {only}:
        return only

    if len(library.parts_of(session, model_id)) != 1 or not links.complete:
        return None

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


def _store_plates(
    session: Session,
    record: ImportRecord,
    parsed: ParsedFile,
    project: SlicerProject,
    rows: Mapping[str, ProjectObject],
    rules: LinkRules,
    model_file_id: UUID,
    chosen: Plate | None,
    derived_plate_ids: set[UUID],
) -> None:
    for parsed_plate in parsed.plates:
        if chosen is None:
            plate = plates.find_or_create_plate(session, project, parsed_plate)
        else:
            plate = chosen
            # A plate entered by hand gets a project once a file backs it.
            plate.project_id = plate.project_id or project.id

        # "Not in this file": such a plate keeps its objects, contents and estimate.
        if parsed.geometry is None and plates.is_only_listed(parsed_plate):
            continue

        # A plate the export only lists keeps the objects and contents it had.
        if on_plate := objects_on_plate(parsed_plate):
            plate.objects = on_plate

        if not refresh_plate(session, plate, rows):
            if plate.unassigned_objects and plate.id in derived_plate_ids:
                # The old contents were these same copies. They now wait for a part again.
                plates.set_contents(session, plate.id, [])
            else:
                _set_contents_without_objects(session, plate, rules)

        plates.apply_slice_data(
            session,
            parsed,
            parsed_plate,
            plate,
            model_file_id=model_file_id,
            stored_file_id=record.stored_file_id,
        )


def _plates_known_by_objects(session: Session, project: SlicerProject) -> set[UUID]:
    """Plates whose contents come from linked objects, not from what the owner entered."""
    linked = {key for key, row in object_rows(session, project.id).items() if row.revision_id}

    return {
        plate.id
        for plate in plates.project_plates(session, project.id)
        if linked & set(plate.objects)
    }


def _set_contents_without_objects(session: Session, plate: Plate, rules: LinkRules) -> None:
    """For plates whose objects say nothing: the upload target or a new revision still can."""
    current = plates.contents_of(session, plate.id)

    # ASSUMPTION(plate-copies): a slice added to one revision, without object names, prints one
    # copy of it.
    if not current and not plate.objects and rules.only_revision is not None:
        plates.set_contents(session, plate.id, [PlateContent(rules.only_revision, 1)])
        return

    if not current or not rules.new_revisions:
        return

    refs = library.revision_refs(session, [content.revision_id for content in current])
    replaced = [
        PlateContent(
            rules.new_revisions.get(refs[content.revision_id].part_id, content.revision_id),
            content.copies,
            content.channels,
        )
        for content in current
    ]
    plates.set_contents(session, plate.id, replaced)


def attach_to_new_model(
    session: Session, record: ImportRecord, parsed: ParsedFile | None, actor: Actor = APP
) -> None:
    title = visible_text(parsed.metadata.get("title")) if parsed else None
    name = record.new_model_name or title or file_stem(record.file_name)
    new = NewModel(name=name[:_MODEL_NAME_MAX], file_name=record.file_name)
    created = library.create_model(session, actor, new)
    record.model_id = created.model_id
    record.starts_model = True

    if parsed is None:
        attach_reference(session, record, created.model_id, None, actor, is_new_model=True)
    else:
        rules = LinkRules(target_revision_id=record.target_revision_id, is_new_model=True)
        attach(session, record, parsed, created.model_id, rules=rules, actor=actor)


def attach_reference(
    session: Session,
    record: ImportRecord,
    model_id: UUID,
    revision_id: UUID | None,
    actor: Actor = APP,
    *,
    is_new_model: bool = False,
) -> UUID:
    """The record's own library reference to the bytes, made once per place.

    ``is_new_model``: the model was made for this file.
    """
    record.model_id = model_id

    if record.model_file_id is None:
        model_file_id = _refer_to_file(
            session, record, model_id, revision_id, actor, record_event=not record.starts_model
        )
        history_changes.record_same_file(session, OWNER, record, is_new_model=is_new_model)

        return model_file_id

    model_file_id = record.model_file_id
    _move_reference(session, record, model_file_id, model_id, revision_id, actor)

    return model_file_id


def _move_reference(
    session: Session,
    record: ImportRecord,
    model_file_id: UUID,
    model_id: UUID,
    revision_id: UUID | None,
    actor: Actor,
) -> None:
    """Takes the reference of an earlier, failed read to where the file belongs now.

    ``revision_id`` None: a file that stays with its model also stays in its revision.
    """
    if library.move_file_to_model(
        session, actor, model_file_id, model_id, record_event=not record.starts_model
    ):
        record.revision_id = None
        _remember_watched(session, record)

    # Within the model no entry: the one about this next read says that the file was read.
    if revision_id is not None and revision_id != record.revision_id:
        library.move_file_to_revision(session, actor, model_file_id, revision_id)
        record.revision_id = revision_id


def _refer_to_file(
    session: Session,
    record: ImportRecord,
    model_id: UUID,
    revision_id: UUID | None,
    actor: Actor,
    *,
    record_event: bool,
) -> UUID:
    """Puts the file under this revision, or with the model as a whole, and remembers where."""
    model_file_id = library.attach_file(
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
        record_event=record_event,
    )
    record.revision_id = revision_id
    record.model_file_id = model_file_id
    _remember_watched(session, record)

    return model_file_id


def _remember_watched(session: Session, record: ImportRecord) -> None:
    if record.watched_path is not None:
        session.execute(
            update(WatchedFile)
            .where(WatchedFile.path == record.watched_path)
            .values(model_id=record.model_id, model_file_id=record.model_file_id)
        )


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
