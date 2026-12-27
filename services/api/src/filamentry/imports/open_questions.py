"""Parts questions that wait side by side for one project, and what an answer to one of them means
for the others.

The same project can come in twice, or with its G-code, before the owner answered. The newer file
has the last word on an object only when it linked the object or gave it another shape.
"""

from collections.abc import Collection, Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.imports import parts
from filamentry.imports.grouping import group_objects
from filamentry.imports.known_parts import match_existing
from filamentry.imports.models import ImportRecord, ProjectObject, SlicerProject
from filamentry.imports.objects import SeenObject, file_objects, object_rows
from filamentry.imports.parsing.types import ParsedFile
from filamentry.library import service as library


def objects_of(record: ImportRecord) -> dict[str, SeenObject]:
    parsed = ParsedFile.model_validate(record.found)

    return {entry.key: entry for entry in file_objects(parsed, record.file_name)}


def files_stored_after(session: Session, record: ImportRecord) -> list[ImportRecord]:
    """The files that changed the same project after this one did.

    References get rising IDs when a file is attached, whenever it was uploaded.
    """
    statement = (
        select(ImportRecord)
        .where(
            ImportRecord.project_id == record.project_id,
            ImportRecord.model_file_id > record.model_file_id,
            ImportRecord.found.is_not(None),
        )
        .order_by(ImportRecord.model_file_id)
    )

    return list(session.scalars(statement))


def keys_decided_later(
    rows: Mapping[str, ProjectObject],
    record: ImportRecord,
    question: Mapping[str, Any],
    later_keys: Collection[str],
) -> set[str]:
    """The objects of this file that a later one linked, or gave another shape."""
    links_when_asked = question.get("links", {})
    decided = set()

    for key, entry in objects_of(record).items():
        row = rows.get(key)

        if row is None or key not in later_keys:
            continue

        was_relinked = row.revision_id is not None and (
            links_when_asked.get(key) != str(row.revision_id)
        )

        if was_relinked or _has_other_shape(row, entry):
            decided.add(key)

    return decided


def lock_questions(
    session: Session, model_id: UUID | None, record: ImportRecord | None = None
) -> None:
    """Locks a model's waiting files, and ``record``, before anything else is locked.

    An answer about one file can settle the others. In one order, two answers at the same moment
    wait for each other instead of both failing.
    """
    session.flush()
    wanted = and_(ImportRecord.model_id == model_id, ImportRecord.question.is_not(None))
    statement = (
        select(ImportRecord)
        .where(or_(wanted, ImportRecord.id == record.id) if record else wanted)
        .order_by(ImportRecord.id)
        .with_for_update()
        # What the other answer changed while we waited for it.
        .execution_options(populate_existing=True)
    )
    session.scalars(statement).all()


def lock_model_to_file(
    session: Session, model_id: UUID, record: ImportRecord | None = None
) -> None:
    """Before anything of the model is read that decides where a file goes. An undo of another file
    can be taking plates, projects or revisions away."""
    lock_questions(session, model_id, record)
    library.lock_models_of_prints(session, model_ids=[model_id])


def settle_others(
    session: Session,
    project: SlicerProject,
    answered_keys: Collection[str],
    answered: ImportRecord | None = None,
) -> None:
    """Takes what the owner just linked out of the other questions about this project.

    A question without anything left to decide is closed. ``answered`` is the file the owner
    answered about; None when objects were linked on the project itself.
    """
    session.flush()
    waiting = session.scalars(
        select(ImportRecord)
        .where(ImportRecord.project_id == project.id, ImportRecord.question.is_not(None))
        .order_by(ImportRecord.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    found = list(waiting)
    rows = object_rows(session, project.id)

    for record in found:
        question = record.question

        if question is None or "parts" not in question or record is answered:
            continue

        shared = objects_of(record).keys() & set(answered_keys)

        if shared:
            is_older = answered is not None and _is_stored_before(record, answered)
            _settle(session, project, record, question, rows, shared, is_older=is_older)


def _settle(
    session: Session,
    project: SlicerProject,
    record: ImportRecord,
    question: dict[str, Any],
    rows: Mapping[str, ProjectObject],
    shared: set[str],
    *,
    is_older: bool,
) -> None:
    objects = objects_of(record)
    still_open = [
        key
        for key, entry in objects.items()
        if rows[key].revision_id is None and not _has_other_shape(rows[key], entry)
    ]

    if not still_open:
        record.question = None
        record.reason = None
        record.finished_at = utc_now()
        return

    links = {key: link for key, link in question.get("links", {}).items() if key not in shared}

    # For an older file these are now links of a later one. For a newer file they are its start.
    if not is_older:
        links |= {key: str(rows[key].revision_id) for key in shared if rows[key].revision_id}

    asked_before = {tuple(part["object_keys"]): part for part in question["parts"]}
    groups = match_existing(
        session, project.model_id, group_objects(list(objects.values())), project.id
    )
    proposed = [
        part
        if shared & set(part["object_keys"])
        else asked_before.get(tuple(part["object_keys"]), part)
        for part in parts.proposal(session, project.model_id, groups)
    ]
    record.question = {**question, "links": links, "parts": proposed}


def _has_other_shape(row: ProjectObject, entry: SeenObject) -> bool:
    return bool(row.fingerprint and entry.fingerprint and row.fingerprint != entry.fingerprint)


def _is_stored_before(record: ImportRecord, other: ImportRecord) -> bool:
    return bool(
        record.model_file_id and other.model_file_id and record.model_file_id < other.model_file_id
    )


def later_revisions(later: Collection[ImportRecord]) -> dict[str, dict[UUID, UUID]]:
    """Per object, the revisions the owner named for the newest waiting file that has it."""
    found: dict[str, dict[UUID, UUID]] = {}

    for record in later:
        named = {
            UUID(part_id): UUID(revision_id)
            for part_id, revision_id in (record.question or {}).get("new_revisions", {}).items()
        }

        for key in objects_of(record):
            found[key] = found.get(key, {}) | named

    return found
