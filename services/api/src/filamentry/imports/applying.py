"""Filing a file as its draft says, in the caller's transaction.

There is one road for everything: a review runs it and takes it back (``review.py``), adding runs
it for real (``adding.py``). So a page never shows another outcome than what is saved.
"""

from dataclasses import replace
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.imports import (
    attaching,
    decisions,
    figure_catch_up,
    filing,
    history_changes,
    locks,
    new_plate,
    parts,
    plate_plan,
    receiving,
    reslice,
    shape_roles,
    shapes,
)
from filamentry.imports.applied import Applied, Subject
from filamentry.imports.applying_figures import add_figures, file_partners, plates_of
from filamentry.imports.contracts import ImportStatus, PlateContent
from filamentry.imports.contracts_adding import Belongs, ShapeMatch, WaitingFor
from filamentry.imports.filled_in import fill_in, value_of
from filamentry.imports.grouping import group_objects
from filamentry.imports.known_models import KnownModel, load_models, shape_index
from filamentry.imports.known_parts import match_existing
from filamentry.imports.linking import LinkRules, PartChoice
from filamentry.imports.models import ImportRecord, SlicerProject
from filamentry.imports.objects import file_objects
from filamentry.imports.pairing import parsed_of
from filamentry.imports.parsing.types import ParsedFile
from filamentry.imports.plates import contents_of, set_contents
from filamentry.imports.references import attach_reference
from filamentry.imports.schemas import PartProposalOut
from filamentry.imports.schemas_adding import BelongsTo, ImportDraft
from filamentry.imports.shape_matches import from_json
from filamentry.imports.upload_order import went_on_since
from filamentry.imports.values import plate_key
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, NewModel, SizeUnit


def apply(session: Session, actor: Actor, subject: Subject) -> Applied:
    record = subject.record
    belongs = subject.draft.belongs_to or BelongsTo(kind=Belongs.NEW_MODEL)
    parsed = parsed_of(record)
    result = Applied()
    locks.lock_files(session, record.id)

    if belongs.kind is Belongs.NEW_MODEL:
        _add_new_model(session, actor, subject, parsed, result)
    else:
        # Before the model is read, and before a new plate or part locks something on its own.
        if belongs.model_id is not None:
            locks.lock_model(session, belongs.model_id)

        model = _model_of(session, belongs)
        result.model_id = model.model_id
        before = history_changes.state_of(session, model.model_id)
        _add_to_model(session, actor, subject, parsed, model, belongs, result)

        if record.model_file_id is not None:
            history_changes.record_file_answer(session, actor, record, before)

    # Its figures or its photo would be left behind without a word.
    if any(is_awaited(partner, subject.draft) for partner in subject.partners):
        result.waiting_for.add(WaitingFor.READING)

    if result.model_id is not None and record.model_file_id is not None:
        result.filed.append(record)
        file_partners(session, actor, subject, parsed, result)

    if record in result.filed:
        _note_unit(session, actor, record, parsed, subject.draft)

    for one in result.filed:
        one.status = ImportStatus.DONE
        one.question = None
        one.added_at = utc_now()
        library.release_file(session, receiving.HOLDER, one.id)

    session.flush()

    return result


def is_awaited(partner: ImportRecord, draft: ImportDraft) -> bool:
    """Whether a file that goes along still has to be read."""
    return partner.status in receiving.BEING_READ and partner.id not in draft.left_out_files


def _note_unit(
    session: Session,
    actor: Actor,
    record: ImportRecord,
    parsed: ParsedFile | None,
    draft: ImportDraft,
) -> None:
    """An STL names no unit, so the owner can. That is his answer about the revision, as on the
    page of the model: what was read from the file stays as it is, and so does an earlier answer."""
    names_unit = parsed is None or parsed.geometry is None or parsed.geometry.unit is not None

    if draft.unit is None or names_unit or record.revision_id is None:
        return

    library.note_unit(session, actor, record.revision_id, SizeUnit(draft.unit))


def _model_of(session: Session, belongs: BelongsTo) -> KnownModel:
    if belongs.model_id is None:
        raise InvalidInputError("Choose the model this file belongs to.")

    # Locked by now, so it is there.
    [found] = load_models(session, [belongs.model_id])

    if found.is_archived:
        raise ConflictError(
            "This model is archived. Bring it back, or choose another model.",
            code="model_archived",
        )

    return found


# --- A new model ----------------------------------------------------------------------------------


def _add_new_model(
    session: Session,
    actor: Actor,
    subject: Subject,
    parsed: ParsedFile | None,
    result: Applied,
) -> None:
    record, draft = subject.record, subject.draft
    filled = fill_in(record, parsed, draft)
    collection = value_of(draft, filled, "collection")
    created = library.create_model(
        session,
        actor,
        NewModel(
            name=value_of(draft, filled, "name") or filled.name,
            description=value_of(draft, filled, "description"),
            creator=value_of(draft, filled, "creator"),
            licence=value_of(draft, filled, "licence"),
            source_url=value_of(draft, filled, "source_url"),
            tags=tuple(draft.tags),
            collections=(collection,) if collection else (),
            file_name=record.file_name,
        ),
    )
    record.starts_model = True
    result.model_id = created.model_id
    result.is_new_model = True
    _fill_empty_model(session, actor, subject, parsed, created.model_id, result)


def _fill_empty_model(
    session: Session,
    actor: Actor,
    subject: Subject,
    parsed: ParsedFile | None,
    model_id: UUID,
    result: Applied,
) -> None:
    """The first file of a model: made for it just now, or a saved link without a file."""
    record = subject.record

    if record.role != FileRole.MODEL:
        attach_reference(session, record, model_id, None, actor, is_new_model=True)
        return

    if parsed is None:
        attach_reference(session, record, model_id, None, actor, is_new_model=True)
    else:
        rules = LinkRules(is_new_model=True)
        attaching.attach(session, record, parsed, model_id, rules=rules, actor=actor)
        _settle_parts(session, actor, subject, result)

    _plate_without_number(session, actor, model_id)

    for plate in plates_of(session, model_id):
        result.plate_of_number[plate_key(plate.slicer_plate_id)] = plate


def _settle_parts(session: Session, actor: Actor, subject: Subject, result: Applied) -> None:
    """A file with two or more parts always goes through the parts step."""
    record, draft = subject.record, subject.draft

    if record.question is None or record.project_id is None:
        return

    if not draft.parts and not draft.one_part:
        result.parts = [PartProposalOut.model_validate(one) for one in record.question["parts"]]
        result.waiting_for.add(WaitingFor.PARTS)
        return

    choices = [
        PartChoice(one.name, one.quantity, one.kind, tuple(one.object_keys), one.existing_part_id)
        for one in draft.parts
    ]
    result.parts = [PartProposalOut.model_validate(one) for one in record.question["parts"]]
    project = session.get_one(SlicerProject, record.project_id)
    decisions.apply_parts(session, actor, record, project, choices, one_part=draft.one_part)


def _plate_without_number(session: Session, actor: Actor, model_id: UUID) -> None:
    """An STL has no plates, so Filamentry makes one: figures need a place. The plate of a .gcode
    holds one copy of the one part, which the page says is assumed."""
    known = plates_of(session, model_id)
    model_parts = library.parts_of(session, model_id)

    if known:
        for plate in known:
            is_unknown = not plate.objects and not contents_of(session, plate.id)

            if is_unknown and len(model_parts) == 1:
                revision_id = parts.revision_for_part(session, actor, model_parts[0])
                set_contents(session, plate.id, [PlateContent(revision_id, 1)])
                figure_catch_up.catch_up(session, [plate.id])

        return

    contents = []

    for part in model_parts:
        revision_id = parts.revision_for_part(session, actor, part)
        contents.append(PlateContent(revision_id, part.quantity if part.name else 1))

    new_plate.make_plate(session, model_id, contents)


# --- A model that is there ------------------------------------------------------------------------


def _add_to_model(
    session: Session,
    actor: Actor,
    subject: Subject,
    parsed: ParsedFile | None,
    model: KnownModel,
    belongs: BelongsTo,
    result: Applied,
) -> None:
    record = subject.record
    is_first_file = not model.plates and not model.shapes
    _check_revision(session, belongs)

    if belongs.kind is Belongs.OLDER_FILE or record.role != FileRole.MODEL:
        attach_reference(session, record, model.model_id, None, actor)
    elif parsed is None:
        attach_reference(session, record, model.model_id, belongs.revision_id, actor)
    elif is_first_file and len(model.parts) == 1:
        _fill_empty_model(session, actor, subject, parsed, model.model_id, result)
    elif filing.is_slice_only(parsed):
        add_figures(session, actor, record, parsed, model, belongs, subject, result)
    else:
        _add_shapes(session, actor, record, parsed, model, belongs, subject, result)


def _add_shapes(
    session: Session,
    actor: Actor,
    record: ImportRecord,
    parsed: ParsedFile,
    model: KnownModel,
    belongs: BelongsTo,
    subject: Subject,
    result: Applied,
) -> None:
    draft = subject.draft
    projects = [
        one
        for one in filing.model_projects(session, model.model_id)
        if not went_on_since(session, one, record)
    ]
    project = reslice.newest_version(session, projects, parsed, record.file_name)
    is_whole_project = belongs.kind is Belongs.PROJECT

    if is_whole_project and project is None:
        project = next((one for one in reversed(projects) if one.fingerprint), None)

    groups = match_existing(
        session,
        model.model_id,
        group_objects(file_objects(parsed, record.file_name)),
        project.id if project else None,
    )
    given_to = _revision_given(session, belongs, draft, len(groups))

    if given_to is not None:
        # The same shape, or "sliced again": every object is a copy of this revision.
        revision_id, part_id = given_to
        links = shape_roles.ShapeLinks(
            {key: revision_id for one in groups for key in one.object_keys}
        )

        if _is_other_shape(session, record, groups[0].fingerprint, revision_id):
            rules = LinkRules(
                target_revision_id=revision_id,
                reshaped_revision_id=revision_id,
                links=links.links,
            )
        else:
            rules = LinkRules(
                target_revision_id=revision_id, accepted_part_ids=[part_id], links=links.links
            )
    else:
        index = shape_index(session, from_json(record.shape_matches))
        plans = shape_roles.plan_rows(groups, model, index, draft)
        question = shape_roles.question_of(plans, model)

        if question is not None:
            result.questions.append(question)

        if any(plan.role is None for plan in plans):
            result.waiting_for.add(WaitingFor.ANSWER)
            return

        links = shape_roles.apply_rows(
            session, actor, model, plans, draft.revision, is_older_file=False
        )
        rules = LinkRules(new_revisions=links.new_revisions, links=links.links)

    rules = replace(rules, for_filaments=subject.for_filaments)
    plan = plate_plan.plan_plates(
        session, parsed, model, links.links, is_whole_project=is_whole_project
    )
    # The plates decide which project the file is a version of: a plate has one project.
    known_project = next(
        (plate.project_id for plate in plan.plate_map.values() if plate.project_id), None
    )

    if known_project is not None:
        project = session.get_one(SlicerProject, known_project)
        plan.plate_map = {
            number: plate
            for number, plate in plan.plate_map.items()
            if plate.project_id in (None, known_project)
        }
        in_project = tuple(
            one for one in plan.parsed.plates if one.slicer_plate_id in plan.plate_map
        )
        plan.parsed = plan.parsed.model_copy(update={"plates": in_project})
    elif not is_whole_project:
        project = None

    attaching.attach(
        session,
        record,
        plan.parsed,
        model.model_id,
        project=project,
        plate_map=plan.plate_map,
        rules=rules,
        actor=actor,
    )
    # Every shape was shown with what it is, so nothing is left to ask about the parts.
    record.question = None

    revisions = set(links.links.values())

    if len(revisions) == 1 and len(groups) == 1:
        [only] = revisions
        library.move_file_to_revision(session, actor, _file_of(record), only)
        record.revision_id = only

    result.plate_of_number |= {plate_key(number): plate for number, plate in plan.plate_map.items()}


def _file_of(record: ImportRecord) -> UUID:
    if record.model_file_id is None:
        raise ValueError("The file has no place in the library yet.")

    return record.model_file_id


def _revision_given(
    session: Session, belongs: BelongsTo, draft: ImportDraft, groups: int
) -> tuple[UUID, UUID] | None:
    """The revision and its part, when the whole file is one that is there."""
    if belongs.kind is not Belongs.REVISION or draft.shapes:
        return None

    if belongs.revision_id is None:
        raise InvalidInputError("Choose the revision this file belongs to.")

    ref = library.revision_refs(session, [belongs.revision_id])[belongs.revision_id]

    return (ref.revision_id, ref.part_id) if groups == 1 else None


def _is_other_shape(
    session: Session, record: ImportRecord, fingerprint: str | None, revision_id: UUID
) -> bool:
    """Neither equal nor close to what the revision has, so it isn't the same part sliced again.
    A shape that wasn't read is unknown, and changes nothing."""
    found = shapes.of_revisions(session, [revision_id]).get(revision_id)

    if fingerprint is None or found is None or found.current is None:
        return False

    known = {one.shape for one in found.current.shapes if one.shape} | found.accepted
    index = shape_index(session, from_json(record.shape_matches))
    alike = (ShapeMatch.SAME, ShapeMatch.CLOSE)

    return bool(known) and all(index.compare(fingerprint, one) not in alike for one in known)


def _check_revision(session: Session, belongs: BelongsTo) -> None:
    """The revision that the file goes to can be deleted while the page is open."""
    # A new revision only names the one that it comes after.
    if belongs.revision_id is None or belongs.kind is Belongs.NEW_REVISION:
        return

    ref = library.revision_refs(session, [belongs.revision_id]).get(belongs.revision_id)

    if ref is None or ref.model_id != belongs.model_id or ref.is_deleted:
        raise ConflictError("This revision is gone. Choose another one.", code="revision_gone")
