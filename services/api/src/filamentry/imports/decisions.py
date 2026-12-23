"""The owner's answers to the questions an import could not settle itself.

Every answer is applied once: repeating it on an answered record changes nothing.
"""

from collections.abc import Sequence
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.imports import filing, manual, parts, plate_choice, plates
from filamentry.imports.attaching import QuestionKind, attach, attach_to_new_model, finish_record
from filamentry.imports.known_parts import holds_newer_revision
from filamentry.imports.linking import (
    AskedAbout,
    LinkRules,
    PartChoice,
    apply_choices,
    link_all_to,
)
from filamentry.imports.models import ImportRecord, SlicerProject
from filamentry.imports.objects import file_objects
from filamentry.imports.parsing.types import ParsedFile
from filamentry.imports.values import plate_key
from filamentry.library import service as library
from filamentry.library.contracts import NewPart


class RevisionAction(StrEnum):
    NEW_REVISION = "new_revision"  # a changed version of one or more parts
    NEW_PART = "new_part"  # a part the model did not have yet
    SAME = "same"  # keep as another file of the current version


def load_record(session: Session, record_id: UUID) -> ImportRecord:
    record = session.get(ImportRecord, record_id, with_for_update=True)

    if record is None:
        raise NotFoundError("This import does not exist.")

    return record


def _open_question(record: ImportRecord, kind: QuestionKind, version: int) -> dict[str, Any] | None:
    """The question to answer, or None when it was answered before."""
    question = record.question

    if question is None:
        return None

    if question["kind"] != kind:
        raise ConflictError("This import is waiting for a different answer.")

    record.check_version(version)

    return question


def _parsed(record: ImportRecord) -> ParsedFile:
    return ParsedFile.model_validate(record.found)


def _close(session: Session, actor: Actor, record: ImportRecord) -> None:
    record.finished_at = utc_now()
    finish_record(session, record, actor)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="import.confirmed",
            target_type="import",
            target_id=record.id,
            target_label=record.file_name,
            summary=f"Confirmed where “{record.file_name}” belongs",
        ),
    )


def choose_owner_of_file(
    session: Session,
    actor: Actor,
    record_id: UUID,
    version: int,
    *,
    project_id: UUID | None = None,
    model_id: UUID | None = None,
    plate_id: UUID | None = None,
    new_model_name: str | None = None,
) -> ImportRecord:
    """A plate, a project, an existing model, or (with none) a new model."""
    record = load_record(session, record_id)

    if _open_question(record, QuestionKind.BELONGS_TO, version) is None:
        return record

    parsed = _parsed(record)
    record.question = None

    if plate_id is not None:
        _attach_to_plate(session, actor, record, parsed, plate_id)
    elif project_id is not None:
        project = session.get(SlicerProject, project_id)

        if project is None:
            raise NotFoundError("This project does not exist.")

        filing.file_into_model(session, record, parsed, project.model_id, actor, chosen=project)
    elif model_id is not None:
        if not library.parts_of(session, model_id):
            raise NotFoundError("This model does not exist.")

        filing.file_into_model(session, record, parsed, model_id, actor)
    else:
        record.new_model_name = new_model_name or record.new_model_name
        attach_to_new_model(session, record, parsed, actor)

    _close(session, actor, record)

    return record


def _attach_to_plate(
    session: Session, actor: Actor, record: ImportRecord, parsed: ParsedFile, plate_id: UUID
) -> None:
    if not plate_choice.is_unplaced_gcode(parsed):
        raise InvalidInputError("This file names its own plates. Choose a project or a model.")

    plate = manual.load_plate(session, plate_id)
    project = session.get(SlicerProject, plate.project_id) if plate.project_id else None
    attach(session, record, parsed, plate.model_id, project=project, plate=plate, actor=actor)


def decide_revision(
    session: Session,
    actor: Actor,
    record_id: UUID,
    version: int,
    action: RevisionAction,
    *,
    part_ids: Sequence[UUID] = (),
    part_name: str | None = None,
    existing_part_name: str | None = None,
) -> ImportRecord:
    record = load_record(session, record_id)
    question = _open_question(record, QuestionKind.NEW_REVISION, version)

    if question is None:
        return record

    parsed = _parsed(record)
    model_id = UUID(question["model_id"])
    project = (
        session.get(SlicerProject, UUID(question["project_id"])) if question["project_id"] else None
    )
    target = record.target_revision_id
    record.question = None

    # The project went on while this question waited: the file stands beside it instead.
    if project and (
        filing.went_on_since(session, project, record)
        or (target and holds_newer_revision(session, project, target))
    ):
        project = None

    if action is RevisionAction.SAME:
        rules = LinkRules(
            target_revision_id=target,
            accepted_part_ids=[UUID(part_id) for part_id in question["part_ids"]],
        )
        attach(session, record, parsed, model_id, project=project, rules=rules, actor=actor)
    elif action is RevisionAction.NEW_PART:
        _add_as_new_part(session, actor, record, parsed, model_id, part_name, existing_part_name)
    else:
        _add_revisions(session, actor, record, parsed, model_id, project, part_ids)

    _close(session, actor, record)

    return record


def _add_as_new_part(
    session: Session,
    actor: Actor,
    record: ImportRecord,
    parsed: ParsedFile,
    model_id: UUID,
    part_name: str | None,
    existing_part_name: str | None,
) -> None:
    if not part_name:
        raise InvalidInputError("Give the new part a name.")

    model_parts = library.parts_of(session, model_id)

    # A simple model's part has no name; it needs one before there is a second part.
    if len(model_parts) == 1 and model_parts[0].name is None:
        first = model_parts[0].part_id
        name = existing_part_name or parts.suggested_first_part_name(session, model_id, first)
        library.rename_part(session, actor, first, name)

    part_id = library.add_part(session, actor, NewPart(model_id, part_name))
    revision_id = parts.add_first_revision(session, actor, part_id)
    # A file uploaded to another revision now belongs to the new part instead.
    record.target_revision_id = None
    rules = LinkRules(added_revision_id=revision_id)
    attach(session, record, parsed, model_id, rules=rules, actor=actor)


def _add_revisions(
    session: Session,
    actor: Actor,
    record: ImportRecord,
    parsed: ParsedFile,
    model_id: UUID,
    project: SlicerProject | None,
    part_ids: Sequence[UUID],
) -> None:
    model_parts = library.parts_of(session, model_id)
    chosen = set(part_ids)

    if not chosen or not chosen <= {part.part_id for part in model_parts}:
        raise InvalidInputError("Choose which parts of this model changed.")

    new_revisions = {
        part_id: parts.add_next_revision(session, actor, model_id, part_id) for part_id in chosen
    }

    if project is not None:
        _mark_changed_plates_stale(session, project.id, new_revisions)

    record.target_revision_id = None
    rules = LinkRules(new_revisions=new_revisions)
    attach(session, record, parsed, model_id, project=project, rules=rules, actor=actor)


def _mark_changed_plates_stale(
    session: Session, project_id: UUID, new_revisions: dict[UUID, UUID]
) -> None:
    """Plates the new file does not hold keep the older version until they are sliced again."""
    contents = {
        plate.id: plates.contents_of(session, plate.id)
        for plate in plates.project_plates(session, project_id)
    }
    used = [content.revision_id for on_plate in contents.values() for content in on_plate]
    refs = library.revision_refs(session, used)

    for plate_id, on_plate in contents.items():
        if any(refs[content.revision_id].part_id in new_revisions for content in on_plate):
            plates.mark_stale(session, plate_id, "The shape changed since this estimate.")


def confirm_parts(
    session: Session,
    actor: Actor,
    record_id: UUID,
    version: int,
    choices: Sequence[PartChoice],
    *,
    one_part: bool = False,
) -> ImportRecord:
    """Names, quantities and kinds in one step; or everything is one part."""
    record = load_record(session, record_id)

    question = _open_question(record, QuestionKind.PARTS, version)

    if question is None or record.project_id is None:
        return record

    project = session.get_one(SlicerProject, record.project_id)
    asked = _asked_about(session, record, question)

    if one_part:
        revision_id = parts.single_part_revision(session, actor, project.model_id)

        if revision_id is None:
            raise ConflictError("This model already has several parts. Link the objects to them.")

        link_all_to(session, project, revision_id, asked)
    else:
        if not choices:
            raise InvalidInputError("Name at least one part.")

        apply_choices(session, actor, project, choices, asked)

    record.question = None
    record.reason = None
    _close(session, actor, record)

    return record


def _asked_about(session: Session, record: ImportRecord, question: dict[str, Any]) -> AskedAbout:
    earlier = {
        key: UUID(revision_id) for key, revision_id in question.get("earlier_links", {}).items()
    }
    refs = library.revision_refs(session, list(earlier.values()))
    # References get rising IDs when a file is attached, whenever it was uploaded.
    later_records = session.scalars(
        select(ImportRecord).where(
            ImportRecord.project_id == record.project_id,
            ImportRecord.model_file_id > record.model_file_id,
            ImportRecord.found.is_not(None),
        )
    )

    return AskedAbout(
        revisions={
            UUID(part_id): UUID(revision_id)
            for part_id, revision_id in question.get("new_revisions", {}).items()
        },
        earlier_links={
            key: refs[revision_id] for key, revision_id in earlier.items() if revision_id in refs
        },
        outdated_keys={
            entry.key
            for later in later_records
            for entry in file_objects(_parsed(later), later.file_name)
        },
        plate_keys={plate_key(plate.slicer_plate_id) for plate in _parsed(record).plates},
    )
