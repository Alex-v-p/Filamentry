"""The library reference of an import: one per file, in the place where the file belongs."""

from uuid import UUID

from sqlalchemy import and_, exists, select, update
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP, OWNER, Actor
from filamentry.imports import history_changes
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, NewModelFile


def attach_reference(
    session: Session,
    record: ImportRecord,
    model_id: UUID,
    revision_id: UUID | None,
    actor: Actor = APP,
    *,
    is_new_model: bool = False,
) -> UUID:
    """The record's library reference to the bytes, made once per place.

    A next read after a failed one ends with the file where a first read would have put it.

    ``is_new_model``: the model was made for this file.
    """
    record.model_id = model_id

    # A reference that another hand-in of the same file also uses stays where that one put it.
    if record.model_file_id is None or _is_shared(session, record):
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

    The place is the one a first read would have given it. So ``revision_id`` None takes the file
    out of the revision it was handed in for, to the model as a whole.
    """
    if library.move_file_to_model(
        session, actor, model_file_id, model_id, record_event=not record.starts_model
    ):
        _remember_watched(session, record)

    # Within the model no entry: the one about this next read says that the file was read.
    library.move_file_to_revision(session, actor, model_file_id, revision_id)
    record.revision_id = revision_id


def _is_shared(session: Session, record: ImportRecord) -> bool:
    is_used_elsewhere = exists().where(
        ImportRecord.model_file_id == record.model_file_id, ImportRecord.id != record.id
    )

    return bool(session.scalar(select(is_used_elsewhere)))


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
            watched_path=_place_in_folder(session, record),
        ),
        record_event=record_event,
    )
    record.revision_id = revision_id
    record.model_file_id = model_file_id
    _remember_watched(session, record)

    return model_file_id


def _place_in_folder(session: Session, record: ImportRecord) -> str | None:
    """Where its file is, or was before it was written over, like any gone file."""
    if record.displaced_file_id is None:
        return record.watched_path

    return session.scalar(
        select(WatchedFile.path).where(WatchedFile.id == record.displaced_file_id)
    )


def _remember_watched(session: Session, record: ImportRecord) -> None:
    if record.displaced_file_id is not None:
        is_its_file = WatchedFile.id == record.displaced_file_id
    elif record.watched_path is not None:
        is_its_file = and_(
            WatchedFile.folder_id.is_not_distinct_from(record.folder_id),
            WatchedFile.path == record.watched_path,
            ~WatchedFile.is_displaced,
        )
    else:
        return

    session.execute(
        update(WatchedFile)
        .where(is_its_file)
        .values(model_id=record.model_id, model_file_id=record.model_file_id)
    )
