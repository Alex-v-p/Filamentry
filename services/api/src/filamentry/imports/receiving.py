"""Taking in one file: looked at, refused or stored, and queued to be read."""

import hashlib
from dataclasses import dataclass
from typing import BinaryIO
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP, OWNER
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.core.settings import get_settings
from filamentry.imports import automatic, gate, locks, pipeline, stored_bytes
from filamentry.imports.contracts import ImportStatus, ImportTargetKind
from filamentry.imports.contracts_adding import Device
from filamentry.imports.filled_in import DEFAULT_COLLECTION
from filamentry.imports.gate import RefusalCode, Refused
from filamentry.imports.intake import safe_name
from filamentry.imports.models import ImportRecord, TurnedDownFile, WatchedFile
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, StoredFileInfo

# What ``library.hold_file`` calls the holds of this module: one for the file of an import, one for
# the file it had before "Replace the file".
HOLDER = "import"
REPLACED_HOLDER = "import_replaced"

BEING_READ = (ImportStatus.QUEUED, ImportStatus.PARSING)
# Read, or found unreadable: it waits for the owner.
WAITING = (ImportStatus.READY, ImportStatus.FAILED)

_CHUNK_BYTES = 1024 * 1024


class HandedIn(BaseModel):
    """What a repeated upload with the same key gets back: the import, or the turned-down row."""

    id: UUID


@dataclass(frozen=True)
class LookedAt:
    name: str
    sha256: str  # tells a repeated request from another one with the same key


def look_at(stream: BinaryIO, name: str | None) -> LookedAt:
    digest = hashlib.sha256()
    stream.seek(0)

    while chunk := stream.read(_CHUNK_BYTES):
        digest.update(chunk)

    stream.seek(0)

    return LookedAt(safe_name(name), digest.hexdigest())


def role_of(stream: BinaryIO, found: LookedAt) -> FileRole:
    """Raises ``Refused`` for the four reasons to turn a file down."""
    return gate.role_of(stream, found.name, get_settings().max_upload_bytes)


def receive(
    session: Session,
    stream: BinaryIO,
    found: LookedAt,
    drop_id: UUID,
    device: Device | None,
    *,
    auto_file: bool = False,
) -> HandedIn:
    """The import of the file, or the row that says why it was turned down."""
    try:
        role = role_of(stream, found)
    except Refused as refusal:
        return turn_down(session, found.name, drop_id, device, refusal)

    stored = store(session, stream)
    known = None if auto_file else _waiting_with(session, stored, role)

    # Two imports with the same bytes would ask the same questions twice (B32.39).
    if known is not None:
        return HandedIn(id=known.goes_with_id or known.id)

    record = new_record(
        session, stored, found, role, drop_id=drop_id, device=device, auto_file=auto_file
    )

    return HandedIn(id=record.id)


def turn_down(
    session: Session, name: str, drop_id: UUID, device: Device | None, refusal: Refused
) -> HandedIn:
    row = TurnedDownFile(
        drop_id=drop_id,
        file_name=name,
        code=refusal.code,
        limit=refusal.limit,
        measured=refusal.measured,
        device=device,
    )
    session.add(row)
    session.flush()

    return HandedIn(id=row.id)


def store(session: Session, stream: BinaryIO) -> StoredFileInfo:
    return library.store_file(session, stream, get_settings().max_upload_bytes)


def _waiting_with(session: Session, stored: StoredFileInfo, role: FileRole) -> ImportRecord | None:
    """An import that still waits and holds these bytes. The same photo or licence can go with
    several downloads, so side files take no part in this."""
    if role is not FileRole.MODEL:
        return None

    return session.scalars(
        select(ImportRecord)
        .where(
            ImportRecord.stored_file_id == stored.id,
            ImportRecord.waits_for_owner,
            ImportRecord.model_draft_id.is_(None),
            ImportRecord.status.in_([*BEING_READ, *WAITING]),
        )
        .order_by(ImportRecord.id)
        .limit(1)
    ).first()


def new_record(
    session: Session,
    stored: StoredFileInfo,
    found: LookedAt,
    role: FileRole,
    *,
    drop_id: UUID,
    device: Device | None = None,
    model_draft_id: UUID | None = None,
    goes_with_id: UUID | None = None,
    auto_file: bool = False,
    watched: WatchedFile | None = None,
    collection: str | None = DEFAULT_COLLECTION,
) -> ImportRecord:
    """Holds the bytes, so nothing removes them while the import waits."""
    record = ImportRecord(
        id=new_id(),
        batch_id=new_id() if auto_file else drop_id,
        drop_id=drop_id,
        source="watched" if watched is not None else "upload",
        folder_id=watched.folder_id if watched is not None else None,
        watched_path=watched.path if watched is not None else None,
        file_name=found.name,
        stored_file_id=stored.id,
        size_bytes=stored.size_bytes,
        role=role,
        status=ImportStatus.QUEUED,
        target_kind=ImportTargetKind.NEW_MODEL,
        waits_for_owner=True,
        device=device,
        model_draft_id=model_draft_id,
        goes_with_id=goes_with_id,
        draft={},
    )
    session.add(record)
    session.flush()
    if auto_file:
        actor = APP if watched is not None else OWNER
        automatic.place_original(session, record, actor, collection=collection)
    else:
        library.hold_file(session, stored.id, HOLDER, record.id)

    queue_reading(session, record)

    return record


def queue_reading(session: Session, record: ImportRecord, *, is_again: bool = False) -> None:
    """Only a file that shows something is opened. The others are ready as they are."""
    if record.role in (FileRole.MODEL, FileRole.IMAGE):
        pipeline.queue_parsing(session, record, is_again=is_again)
    else:
        record.status = ImportStatus.DONE if record.automatic else ImportStatus.READY
        record.finished_at = utc_now()
        if not record.automatic:
            pipeline.after_reading(session, record)


def load_waiting(session: Session, import_id: UUID) -> ImportRecord:
    """The import that the owner still has to add, locked. A file that goes with another one leads
    to that one."""
    # All of them at once: what the page shows afterwards needs the others too.
    locks.lock_files(session, import_id)
    record = _locked(session, import_id)

    if record is not None and record.goes_with_id is not None:
        record = _locked(session, record.goes_with_id)

    if record is None or record.model_draft_id is not None or not record.waits_for_owner:
        raise NotFoundError("This import does not exist.")

    if record.status == ImportStatus.DONE:
        raise ConflictError(
            "This file was added already.",
            code="already_added",
            context={"model_id": str(record.model_id) if record.model_id else None},
        )

    if record.gone_at is not None:
        raise ConflictError("This file was discarded.", code="discarded")

    return record


def _locked(session: Session, import_id: UUID) -> ImportRecord | None:
    session.flush()

    return session.get(ImportRecord, import_id, with_for_update=True, populate_existing=True)


def read_again(session: Session, import_id: UUID) -> None:
    """ "Read it again": two new tries, also for a file whose shape was too detailed."""
    locks.lock_files(session, import_id)
    record = _locked(session, import_id)

    if record is None or not record.automatic:
        record = load_waiting(session, import_id)
    elif record.gone_at is not None or record.status != ImportStatus.FAILED:
        raise ConflictError("Only a saved file that could not be read can be read again.")

    if record.status in BEING_READ:
        return

    _forget_reading(record)
    queue_reading(session, record, is_again=True)


def _forget_reading(record: ImportRecord) -> None:
    record.found = None
    record.problem_limit = None
    record.problem_measured = None
    record.shape_matches = None


def replace_file(session: Session, import_id: UUID, stream: BinaryIO, found: LookedAt) -> None:
    """The same import with another file. What the owner typed stays; a guess is made again."""
    record = load_waiting(session, import_id)
    role = role_of(stream, found)

    if role is not FileRole.MODEL:
        raise Refused(RefusalCode.TYPE)

    stored = store(session, stream)

    if stored.id == record.stored_file_id:
        return

    earlier = _replaced_file_of(record)
    # The first file stays until its undo has passed, see ``discarding.clean_up``.
    library.hold_file(session, record.stored_file_id, REPLACED_HOLDER, record.id)
    record.replaced_file = {
        "stored_file_id": str(record.stored_file_id),
        "file_name": record.file_name,
        "at": utc_now().isoformat(),
    }
    take_file(session, record, stored, found.name, role)

    # Replaced twice in a row: only the last one can come back.
    if earlier is not None:
        stored_bytes.remove_unused(session, [earlier])


def _replaced_file_of(record: ImportRecord) -> UUID | None:
    return UUID(record.replaced_file["stored_file_id"]) if record.replaced_file else None


def undo_replacing(session: Session, import_id: UUID) -> None:
    """The first file is back, as long as its bytes are kept."""
    record = load_waiting(session, import_id)
    earlier = record.replaced_file

    if earlier is None:
        raise ConflictError("The first file is gone.", code="too_late")

    stored = library.stored_file_path(session, UUID(earlier["stored_file_id"]))
    info = StoredFileInfo(UUID(earlier["stored_file_id"]), stored.name, stored.stat().st_size)
    replacement = record.stored_file_id
    record.replaced_file = None
    take_file(session, record, info, earlier["file_name"], FileRole.MODEL)
    library.release_file(session, REPLACED_HOLDER, record.id)
    stored_bytes.remove_unused(session, [replacement])


def take_file(
    session: Session, record: ImportRecord, stored: StoredFileInfo, name: str, role: FileRole
) -> None:
    library.hold_file(session, stored.id, HOLDER, record.id)
    record.stored_file_id = stored.id
    record.file_name = name
    record.size_bytes = stored.size_bytes
    record.role = role
    # The answers were about the other file.
    record.draft = {
        field: value for field, value in (record.draft or {}).items() if field in _TYPED_FIELDS
    }
    _forget_reading(record)
    queue_reading(session, record)


_TYPED_FIELDS = {
    "name",
    "collection",
    "tags",
    "creator",
    "licence",
    "source_url",
    "description",
    "left_out_files",
}


def add_sliced_file(session: Session, import_id: UUID, stream: BinaryIO, found: LookedAt) -> None:
    """ "Add the .gcode" on a review page: it goes with this import."""
    record = load_waiting(session, import_id)

    if not found.name.lower().endswith(".gcode"):
        raise ConflictError("Only a .gcode can be added here.", code="only_gcode")

    role = role_of(stream, found)
    new_record(
        session,
        store(session, stream),
        found,
        role,
        drop_id=record.drop_id or record.batch_id,
        goes_with_id=record.id,
    )
    # The page of the import is about more files now.
    record.updated_at = utc_now()
