"""Storing the plates of a file: what is on them, their slices, and how its figures compare."""

from collections.abc import Mapping
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.imports import (
    figure_catch_up,
    figure_events,
    figure_history,
    figure_store,
    figure_takeovers,
    plates,
    shapes,
)
from filamentry.imports.contracts import PlateContent
from filamentry.imports.figure_facts import JoiningFile, PartLink
from filamentry.imports.linking import LinkRules
from filamentry.imports.models import ImportRecord, Plate, ProjectObject, SlicerProject
from filamentry.imports.objects import objects_on_plate, refresh_plate
from filamentry.imports.parsing.types import ParsedFile
from filamentry.library import service as library


def store_plates(
    session: Session,
    project: SlicerProject,
    file: JoiningFile,
    rows: Mapping[str, ProjectObject],
    rules: LinkRules,
    actor: Actor,
    chosen: Plate | None,
    derived_plate_ids: set[UUID],
    plate_map: Mapping[str, Plate],
) -> None:
    """``rows``: the objects of the project with their links. ``chosen``: the plate that a file
    without a plate number was matched to. ``plate_map``: the plate for each number in the file."""
    task = figure_store.new_task()
    model_plates = session.scalars(select(Plate.id).where(Plate.model_id == project.model_id))
    before = {
        plate_id: state.project
        for plate_id, state in figure_catch_up.present_states(session, model_plates.all()).items()
    }
    joined = {}

    for parsed_plate in file.parsed.plates:
        known = chosen or plate_map.get(parsed_plate.slicer_plate_id)

        if known is None:
            plate = plates.find_or_create_plate(session, project, parsed_plate)
        else:
            plate = known
            # A plate entered by hand gets a project once a file backs it.
            plate.project_id = plate.project_id or project.id

        # "Not in this file": such a plate keeps its objects, contents and estimate.
        if file.parsed.geometry is None and plates.is_only_listed(parsed_plate):
            continue

        on_plate = objects_on_plate(parsed_plate)
        # A plate that has a layout only gets another one from the file that is its project.
        plate.objects = plate.objects or on_plate
        if not parsed_plate.contents_incomplete or plate.objects:
            _refresh_contents(session, plate, rows, rules, derived_plate_ids)
        elif not plates.contents_of(session, plate.id):
            # Do not infer one copy from the model's only revision.
            plate.unassigned_objects = ["Unrecognised piece"]

        if parsed_plate.has_slice or parsed_plate.payload_sha256:
            plates.add_slice(
                session,
                plate,
                file.parsed,
                parsed_plate,
                model_file_id=file.model_file_id,
                stored_file_id=file.stored_file_id,
            )

        state = figure_events.join_plate(session, actor, plate, file, parsed_plate, task)
        joined[plate.id] = state
        here = state.project

        if on_plate and here is not None and here.file.file == str(file.model_file_id):
            plate.objects = on_plate
            _refresh_contents(session, plate, rows, rules, derived_plate_ids)

        figure_store.follow_slice(session, plate.id)

    figure_catch_up.catch_up_model(session, project.model_id)
    figure_history.record_projects_replaced(
        session, project.model_id, figure_takeovers.between(before, joined)
    )


def _refresh_contents(
    session: Session,
    plate: Plate,
    rows: Mapping[str, ProjectObject],
    rules: LinkRules,
    derived_plate_ids: set[UUID],
) -> None:
    state = figure_store.read_states(session, [plate.id]).get(plate.id)

    # The owner said what is on it, and it still has the same objects.
    if state is not None and state.names_all_of(plate.objects):
        return

    if refresh_plate(session, plate, rows):
        return

    if plate.unassigned_objects and plate.id in derived_plate_ids:
        # The old contents were these same copies. They now wait for a part again.
        plates.set_contents(session, plate.id, [])
    else:
        _set_contents_without_objects(session, plate, rules)


def joining_file(
    session: Session,
    record: ImportRecord,
    parsed: ParsedFile,
    rows: Mapping[str, ProjectObject],
    rules: LinkRules,
    model_file_id: UUID,
    *,
    is_same_project_again: bool,
) -> JoiningFile:
    """What the plates have to know about the file, and its shapes noted with their revisions."""
    linked = {key: row.revision_id for key, row in rows.items() if row.revision_id is not None}
    named = {rules.target_revision_id, rules.added_revision_id, *rules.new_revisions.values()}
    given_to = frozenset(one for one in named if one is not None)
    refs = library.revision_refs(session, list({*linked.values(), *given_to}))
    links = {
        key: PartLink(str(refs[revision_id].part_id), str(revision_id))
        for key, revision_id in linked.items()
    }
    model_id = record.model_id
    has_one_part = model_id is not None and len(library.parts_of(session, model_id)) == 1
    file = JoiningFile(
        parsed=parsed,
        model_file_id=model_file_id,
        stored_file_id=record.stored_file_id,
        batch_id=record.batch_id,
        links=links,
        given_to=given_to,
        named_parts={str(one): str(refs[one].part_id) for one in given_to if one in refs},
        is_same_project_again=is_same_project_again,
        # With one part it can also be the same shape for another filament (M73 of D2), so the rule
        # looks at that first.
        is_whole_project=is_same_project_again and not has_one_part,
        has_one_part=has_one_part,
        for_filaments=rules.for_filaments,
    )
    shapes.note_file(
        session,
        file,
        accepted_part_ids=rules.accepted_part_ids,
        reshaped_revision_id=rules.reshaped_revision_id,
    )

    return file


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
