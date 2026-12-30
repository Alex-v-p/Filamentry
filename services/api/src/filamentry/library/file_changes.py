"""Renaming a file and taking it out of its model. Moving one is in ``file_moves.py``.

What a file said about plates lives in ``imports``, so the routes are there: they call these
functions and ``imports`` in one transaction, and ``imports`` writes the history of a removal.
"""

from collections.abc import Collection
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, Issue, NotFoundError
from filamentry.library import history_page_text
from filamentry.library.contracts import RemovedFile
from filamentry.library.files import hold_file
from filamentry.library.indexing import reindex
from filamentry.library.models import FileHold, ModelFile, Revision
from filamentry.library.models import RemovedFile as RemovedFileRow
from filamentry.library.records import file_item, get_model, get_model_file, log, model_item
from filamentry.library.text import clean_label
from filamentry.library.undo_rows import FILE_ROWS, row_from_json, row_to_json, rows_of
from filamentry.library.undo_values import file_value

# Under this name the library holds the bytes of a file that can still be put back.
_REMOVED = "library_removed_file"

_LONGEST_NAME = 120


def _lock_file(session: Session, model_file_id: UUID) -> ModelFile:
    reference = get_model_file(session, model_file_id)
    get_model(session, reference.model_id, lock=True)
    # As the lock holder before us left it.
    found = session.get(ModelFile, model_file_id, populate_existing=True)

    if found is None:
        raise NotFoundError("This file is not in the library.")

    return found


def _ending(name: str) -> str:
    """Of ``plate.gcode.3mf`` that is ``.gcode.3mf``."""
    path = PurePosixPath(name)
    is_sliced = path.suffix.lower() == ".3mf" and path.stem.lower().endswith(".gcode")

    return name[-len(".gcode.3mf") :] if is_sliced else path.suffix


def _invalid_file_name(code: str, message: str) -> InvalidInputError:
    return InvalidInputError(message, issues=[Issue(code=code, field="name", message=message)])


def rename_file(session: Session, actor: Actor, model_file_id: UUID, name: str) -> UUID | None:
    """Only the name in Filamentry changes, never the content. The ending stays what it was."""
    reference = _lock_file(session, model_file_id)
    try:
        name = clean_label(name, "A file name")
    except InvalidInputError as invalid:
        raise _invalid_file_name("file_name_missing", "Enter a file name.") from invalid
    old_name = reference.display_name

    if name == old_name:
        return None

    if reference.watched_path is not None:
        raise ConflictError(
            "This file is in a watched folder. Rename it there.", code="in_watched_folder"
        )

    if "/" in name or "\\" in name:
        raise _invalid_file_name("file_name_path", "A name can't contain / or \\.")

    if len(name) > _LONGEST_NAME:
        raise _invalid_file_name("file_name_length", f"Use at most {_LONGEST_NAME} characters.")

    if _ending(name).lower() != _ending(old_name).lower() or not PurePosixPath(name).stem:
        ending = _ending(old_name)
        message = f"Keep the {ending} ending." if ending else "Use a name without an extension."
        raise _invalid_file_name("file_extension", message)

    before = rows_of(session, [reference.model_id], tables=FILE_ROWS)
    reference.display_name = name
    session.flush()
    item = model_item(get_model(session, reference.model_id))
    words = history_page_text.file_renamed(old_name, name)
    event_id = log(
        session,
        actor,
        "file.renamed",
        item,
        words.sentence,
        words.detail,
        models=[item],
        before=before,
        items=[file_item(reference)],
        changes={"file_name": change(old_name, name)},
        changed_values=[file_value(reference.id, "name")],
    )
    reindex(session, reference.model_id)

    return event_id


def remove_file(session: Session, model_file_id: UUID) -> RemovedFile:
    """Takes a file out of its model, without history: the caller writes it.

    Its bytes stay on the disk. Whatever removes unused originals does that later, and only when
    no model, no hold and no undo needs them any more. A file from a watched folder is only
    forgotten: ``restore_file`` puts it back, so its bytes are held until then.
    """
    reference = _lock_file(session, model_file_id)
    removed = RemovedFile(
        model_file_id=reference.id,
        model_id=reference.model_id,
        revision_id=reference.revision_id,
        stored_file_id=reference.stored_file_id,
        display_name=reference.display_name,
        can_be_restored=reference.watched_path is not None,
    )

    if removed.can_be_restored:
        session.add(
            RemovedFileRow(
                model_file_id=reference.id,
                model_id=reference.model_id,
                reference=row_to_json(reference),
                removed_at=utc_now(),
            )
        )
        hold_file(session, reference.stored_file_id, _REMOVED, reference.id)

    session.delete(reference)
    reindex(session, removed.model_id)

    return removed


def restore_file(session: Session, model_file_id: UUID) -> None:
    """Puts a forgotten file back where it was, with the same ID. A repeat changes nothing."""
    if session.get(ModelFile, model_file_id) is not None:
        return

    row = session.get(RemovedFileRow, model_file_id)

    if row is None:
        raise NotFoundError("This file can't be put back.")

    model = get_model(session, row.model_id, lock=True)
    row = session.get(RemovedFileRow, model_file_id, populate_existing=True)

    # Another request put it back while this one waited.
    if row is None:
        return

    reference = row_from_json(ModelFile, row.reference)

    # A picture that was chosen for the model since then stays the one.
    if reference.is_cover and _has_cover(session, model.id):
        reference.is_cover = False

    revision = session.get(Revision, reference.revision_id) if reference.revision_id else None

    if revision is not None and revision.archived_at is not None:
        raise ConflictError(
            "The revision of this file is deleted. Add the file again.", code="revision_deleted"
        )

    session.add(reference)
    session.flush()
    forget_removed_files(session, [model_file_id])
    reindex(session, model.id)


def _has_cover(session: Session, model_id: UUID) -> bool:
    cover = select(ModelFile.id).where(ModelFile.model_id == model_id, ModelFile.is_cover)

    return session.scalar(cover.limit(1)) is not None


def forget_removed_files(session: Session, model_file_ids: Collection[UUID]) -> None:
    """They can't be put back from here on, so nothing holds their bytes any more."""
    session.execute(
        delete(FileHold).where(
            FileHold.holder_type == _REMOVED, FileHold.holder_id.in_(model_file_ids)
        )
    )
    session.execute(delete(RemovedFileRow).where(RemovedFileRow.model_file_id.in_(model_file_ids)))
