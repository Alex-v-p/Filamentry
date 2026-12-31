"""Keep a stable watched original using the same intake policy as a drop."""

from pathlib import PurePosixPath
from typing import BinaryIO
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports import gcode_names, receiving, stored_bytes, watched_moves
from filamentry.imports.drops.models import Drop
from filamentry.imports.folders import left_out
from filamentry.imports.folders.drops import Drops
from filamentry.imports.folders.models import Folder
from filamentry.imports.intake import safe_name
from filamentry.imports.known_models import load_models
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.receiving import LookedAt
from filamentry.imports.watched_states import FileState
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, StoredFileInfo


def check_content(stream: BinaryIO, path: str) -> FileRole:
    """Raises ``Refused`` for what the upload form turns down too. The stream ends at its start."""
    return receiving.role_of(stream, LookedAt(safe_name(path), ""))


def bring_in(
    session: Session, folder: Folder, row: WatchedFile, stored: StoredFileInfo, drops: Drops
) -> bool:
    """False when the owner left this content out before: then nothing is kept of it."""
    if left_out.is_left_out(session, folder.id, stored.sha256):
        # The place still belongs to its file in the library when it holds a version of that.
        row.state = FileState.LEFT_OUT if row.model_file_id is None else FileState.IMPORTED
        row.stored_file_id = None
        stored_bytes.remove_unused(session, [stored.id])

        return False

    with library_file(session, stored) as stream:
        role = check_content(stream, row.path)

    row.state = FileState.IMPORTED

    if folder.automatic:
        watched_moves.release_path(session, row.path, keep_stored_file_id=stored.id)
        drop_id = drops.id_for(row.path, lambda _: False)

        if session.get(Drop, drop_id) is None:
            # The next check can find this group even if this worker stops without warning.
            session.add(Drop(id=drop_id))

        make_import(session, folder, row, stored, role, drop_id=drop_id)
        return True

    # In the review-first flow the newer file replaces one that still waits for a decision.
    waiting = watched_moves.lock_waiting_imports(session, row.path)

    if waiting:
        _replace(session, waiting[0], stored, safe_name(row.path), role)
    else:
        drop_id = drops.id_for(row.path, lambda stem: _is_model_called(session, stem))
        make_import(session, folder, row, stored, role, drop_id=drop_id)

    return True


def library_file(session: Session, stored: StoredFileInfo) -> BinaryIO:
    """The copy in the library, so that the owner's file is read only once."""
    return library.stored_file_path(session, stored.id).open("rb")


def _is_model_called(session: Session, stem: str) -> bool:
    return any(
        gcode_names.comparable(name) == stem
        for model in load_models(session)
        for name in model.names
    )


def _replace(
    session: Session, record: ImportRecord, stored: StoredFileInfo, name: str, role: FileRole
) -> None:
    earlier = record.stored_file_id
    receiving.take_file(session, record, stored, name, role)
    session.flush()
    stored_bytes.remove_unused(session, [earlier])


def make_import(
    session: Session,
    folder: Folder,
    row: WatchedFile,
    stored: StoredFileInfo,
    role: FileRole,
    *,
    drop_id: UUID,
    goes_with_id: UUID | None = None,
    name: str | None = None,
) -> ImportRecord:
    """``name``: what the owner called the model. Else it is made from the file."""
    looked_at = LookedAt(PurePosixPath(row.path).name, stored.sha256)
    record = receiving.new_record(
        session,
        stored,
        looked_at,
        role,
        drop_id=drop_id,
        goes_with_id=goes_with_id,
        auto_file=folder.automatic,
        watched=row,
        collection=folder.collection,
    )
    record.draft = {"collection": folder.collection, **({"name": name} if name else {})}
    session.flush()

    return record
