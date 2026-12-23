"""The owner's answers to the questions an import could not settle itself.

Every answer is applied once: repeating it on an answered record changes nothing.
"""

from collections.abc import Sequence
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.imports import filing, parts, plates
from filamentry.imports.filing import QuestionKind
from filamentry.imports.models import ImportRecord, SlicerProject
from filamentry.imports.parsing.types import ParsedFile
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
    filing.finish_record(session, record, actor)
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
    new_model_name: str | None = None,
) -> ImportRecord:
    """A project, an existing model, or (with neither) a new model."""
    record = load_record(session, record_id)

    if _open_question(record, QuestionKind.BELONGS_TO, version) is None:
        return record

    parsed = _parsed(record)
    record.question = None

    if project_id is not None:
        project = session.get(SlicerProject, project_id)

        if project is None:
            raise NotFoundError("This project does not exist.")

        filing.attach(session, record, parsed, project.model_id, project=project, actor=actor)
    elif model_id is not None:
        if not library.parts_of(session, model_id):
            raise NotFoundError("This model does not exist.")

        filing.attach(session, record, parsed, model_id, actor=actor)
    else:
        record.new_model_name = new_model_name or record.new_model_name
        filing.attach_to_new_model(session, record, parsed, actor)

    _close(session, actor, record)

    return record


def decide_revision(
    session: Session,
    actor: Actor,
    record_id: UUID,
    version: int,
    action: RevisionAction,
    *,
    part_ids: Sequence[UUID] = (),
    part_name: str | None = None,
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
    record.question = None

    if action is RevisionAction.SAME:
        filing.attach(session, record, parsed, model_id, project=project, actor=actor)
    elif action is RevisionAction.NEW_PART:
        _add_as_new_part(session, actor, record, parsed, model_id, part_name)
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
) -> None:
    if not part_name:
        raise InvalidInputError("Give the new part a name.")

    part_id = library.add_part(session, actor, NewPart(model_id, part_name))
    revision_id = parts.add_first_revision(session, actor, part_id)
    # A file uploaded to another revision now belongs to the new part instead.
    record.target_revision_id = None
    filing.attach(session, record, parsed, model_id, revision_id=revision_id, actor=actor)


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
    # Only a model of one part can tie the file to that revision; otherwise it covers the model.
    revision_id = next(iter(new_revisions.values())) if len(model_parts) == 1 else None

    if project is not None:
        old = [
            content
            for plate in plates.project_plates(session, project.id)
            for content in plates.contents_of(session, plate.id)
        ]
        refs = library.revision_refs(session, [content.revision_id for content in old])
        replacements = {
            revision: new_revisions[ref.part_id]
            for revision, ref in refs.items()
            if ref.part_id in new_revisions
        }
        filing.replace_revisions(session, project.id, replacements)
        filing.mark_shape_changed(session, project.id)
        record.target_revision_id = None

    filing.attach(
        session,
        record,
        parsed,
        model_id,
        revision_id=revision_id,
        project=project,
        actor=actor,
    )


def confirm_parts(
    session: Session,
    actor: Actor,
    record_id: UUID,
    version: int,
    choices: Sequence[parts.PartChoice],
    *,
    one_part: bool = False,
) -> ImportRecord:
    """Names, quantities and optional flags in one step; or everything is one part."""
    record = load_record(session, record_id)

    if _open_question(record, QuestionKind.PARTS, version) is None or record.project_id is None:
        return record

    project = session.get_one(SlicerProject, record.project_id)

    if one_part:
        revision_id = parts.single_part_revision(session, actor, project.model_id)

        if revision_id is None:
            raise ConflictError("This model already has several parts. Link the objects to them.")

        objects = {
            name: revision_id
            for plate in plates.project_plates(session, project.id)
            for name in plate.object_names
        }
        parts.link_objects(session, project.id, objects)
        project.revision_id = revision_id
        notes: list[str] = []
    else:
        if not choices:
            raise InvalidInputError("Name at least one part.")

        notes = parts.apply_parts(session, actor, project, choices)

    record.question = None
    record.reason = " ".join(notes) or None
    _close(session, actor, record)

    return record
