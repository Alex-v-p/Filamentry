"""Accepting handed-in files: recognise them, note duplicates and queue the reading."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.imports import attaching, pipeline
from filamentry.imports.contracts import ImportStatus, ImportTarget, ImportTargetKind
from filamentry.imports.models import ImportRecord
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, NewModel, StoredFileInfo

MODEL_SUFFIXES = (".stl", ".3mf", ".gcode")
CAD_SUFFIXES = (".step", ".stp", ".f3d", ".scad", ".fcstd", ".iges", ".igs")
DOCUMENT_SUFFIXES = (".txt", ".md", ".doc", ".docx", ".odt", ".rtf", ".pdf", ".csv")
# A command is a letter and a number, then a space, a comment or the end of the line.
GCODE_COMMAND = re.compile(rb"^[GMT]\d+(\.\d+)?(\s|;|$)")
SLICER_COMMENTS = (b"HEADER_BLOCK", b"OrcaSlicer", b"PrusaSlicer", b"BambuStudio")
SNIFF_BYTES = 64 * 1024
IMAGE_STARTS = (b"\x89PNG", b"\xff\xd8\xff", b"GIF8")


@dataclass(frozen=True)
class HandedFile:
    name: str
    stored: StoredFileInfo


def safe_name(name: str | None) -> str:
    """Only the last path element, without control characters."""
    last = PurePosixPath((name or "").replace("\\", "/")).name
    cleaned = "".join(character for character in last if character.isprintable()).strip()

    return cleaned[-200:] or "file"


def classify(path: Path, name: str) -> FileRole:
    """Model files get read; the contents decide, the name only helps with damaged ones."""
    with path.open("rb") as stream:
        head = stream.read(SNIFF_BYTES)
        size = path.stat().st_size
        stream.seek(max(size - SNIFF_BYTES, 0))
        tail = stream.read(SNIFF_BYTES)

    suffix = PurePosixPath(name).suffix.lower()

    if head.startswith(b"PK"):
        # A zip's member names are readable at its start and end without unpacking anything.
        members = head + tail
        has_model_part = b".model" in members and (
            b"3D/" in members or b"[Content_Types].xml" in members
        )

        if suffix in MODEL_SUFFIXES or (has_model_part and suffix not in DOCUMENT_SUFFIXES):
            return FileRole.MODEL

        return FileRole.DOCUMENT if suffix in DOCUMENT_SUFFIXES else FileRole.OTHER

    if head.startswith(IMAGE_STARTS) or (head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
        return FileRole.IMAGE

    if head.startswith(b"%PDF"):
        return FileRole.DOCUMENT

    # A known name wins over a guess from the contents.
    if suffix in MODEL_SUFFIXES:
        return FileRole.MODEL

    if suffix in CAD_SUFFIXES:
        return FileRole.CAD_SOURCE

    if suffix in DOCUMENT_SUFFIXES:
        return FileRole.DOCUMENT

    return FileRole.MODEL if _looks_like_mesh_or_gcode(head, size) else FileRole.OTHER


def _looks_like_mesh_or_gcode(head: bytes, size: int) -> bool:
    if head.startswith(b"solid") and b"facet" in head:
        return True

    # Binary STL: 80 bytes of header, a triangle count and 50 bytes per triangle.
    if len(head) >= 84 and size == 84 + 50 * int.from_bytes(head[80:84], "little"):
        return True

    lines = [line.strip() for line in head.splitlines()[:50] if line.strip()]
    commands = [line for line in lines if not line.startswith(b";")]

    if not all(GCODE_COMMAND.match(line) for line in commands):
        return False

    # Comments alone count only when a slicer wrote them.
    return bool(commands) or any(marker in head for marker in SLICER_COMMENTS)


def check_target(session: Session, target: ImportTarget) -> None:
    if target.kind is ImportTargetKind.REVISION:
        if target.revision_id is None:
            raise NotFoundError("Choose the revision to add these files to.")

        attaching.revision_ref(session, target.revision_id)
    elif target.kind is ImportTargetKind.MODEL and (
        target.model_id is None or not library.parts_of(session, target.model_id)
    ):
        raise NotFoundError("This model does not exist.")


def accept_files(
    session: Session,
    actor: Actor,
    files: Sequence[HandedFile],
    target: ImportTarget,
    *,
    keep_duplicates: bool = False,
) -> list[ImportRecord]:
    """One batch: files handed in together are matched with each other."""
    check_target(session, target)
    batch_id = new_id()
    records = [
        _new_record(session, actor, batch_id, file, target, keep_duplicates) for file in files
    ]

    for record in records:
        if record.status == ImportStatus.QUEUED and record.role == FileRole.MODEL:
            pipeline.queue_parsing(session, record)

    place_attachments(session, actor, batch_id)
    session.flush()

    return records


def _new_record(
    session: Session,
    actor: Actor,
    batch_id: UUID,
    file: HandedFile,
    target: ImportTarget,
    keep_duplicates: bool,
) -> ImportRecord:
    original = session.scalar(
        select(ImportRecord)
        .where(
            ImportRecord.stored_file_id == file.stored.id,
            ImportRecord.status.not_in([ImportStatus.CANCELLED, ImportStatus.DUPLICATE]),
        )
        .order_by(ImportRecord.id)
        .limit(1)
    )
    is_waiting_for_choice = original is not None and not keep_duplicates
    record = ImportRecord(
        batch_id=batch_id,
        source="upload",
        file_name=file.name,
        stored_file_id=file.stored.id,
        size_bytes=file.stored.size_bytes,
        role=classify(library.stored_file_path(session, file.stored.id), file.name),
        status=ImportStatus.DUPLICATE if is_waiting_for_choice else ImportStatus.QUEUED,
        target_kind=target.kind,
        target_model_id=target.model_id,
        target_revision_id=target.revision_id,
        new_model_name=target.new_model_name,
        keep_separate=original is not None,
        duplicate_of_id=original.id if original else None,
    )
    session.add(record)
    session.flush()

    if original is not None and keep_duplicates:
        _record_kept_duplicate(session, actor, record)

    return record


def _record_kept_duplicate(session: Session, actor: Actor, record: ImportRecord) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="file.duplicate_linked",
            target_type="import",
            target_id=record.id,
            target_label=record.file_name,
            summary=f"Kept “{record.file_name}” as a separate reference to a known file",
        ),
    )


def place_attachments(session: Session, actor: Actor, batch_id: UUID) -> None:
    """Attaches files that need no reading, unless a model file of the batch comes first."""
    records = list(
        session.scalars(
            select(ImportRecord).where(ImportRecord.batch_id == batch_id).order_by(ImportRecord.id)
        )
    )
    waiting = [r for r in records if r.role != FileRole.MODEL and r.status == ImportStatus.QUEUED]

    if not waiting:
        return

    first = waiting[0]
    model_id = first.target_model_id
    model_files = [
        r
        for r in records
        if r.role == FileRole.MODEL
        and r.status not in (ImportStatus.CANCELLED, ImportStatus.DUPLICATE)
    ]

    if first.target_kind == ImportTargetKind.REVISION and first.target_revision_id:
        model_id = attaching.revision_ref(session, first.target_revision_id).model_id
    elif model_id is None:
        model_id = next((r.model_id for r in model_files if r.model_id), None)
        is_undecided = any(
            r.role == FileRole.MODEL and r.status == ImportStatus.DUPLICATE for r in records
        )

        if model_id is None and (model_files or is_undecided):
            return

        if model_id is None:
            model_id = _model_of_cancelled(session, records)

    if model_id is None:
        name = first.new_model_name or PurePosixPath(first.file_name).stem
        model_id = library.create_model(session, actor, NewModel(name=name)).model_id

    attaching.attach_waiting(session, batch_id, model_id, actor)


def _model_of_cancelled(session: Session, records: Sequence[ImportRecord]) -> UUID | None:
    """When the only model file was a cancelled copy, the others belong to the known one."""
    for record in records:
        if record.role == FileRole.MODEL and record.duplicate_of_id:
            return session.get_one(ImportRecord, record.duplicate_of_id).model_id

    return None


def retry(session: Session, actor: Actor, record: ImportRecord) -> None:
    """Reads a file again after it could not be read."""
    # Already on its way again.
    if record.status in (ImportStatus.QUEUED, ImportStatus.PARSING):
        return

    if record.status != ImportStatus.FAILED:
        raise ConflictError("Only a file that could not be read can be tried again.")

    pipeline.queue_parsing(session, record)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="import.retried",
            target_type="import",
            target_id=record.id,
            target_label=record.file_name,
            summary=f"Reading “{record.file_name}” again",
        ),
    )


def keep_duplicate(session: Session, actor: Actor, record: ImportRecord) -> None:
    """The owner wants a second, separate reference to bytes the library has."""
    if record.status == ImportStatus.CANCELLED:
        raise ConflictError("This import was cancelled. Add the file again to keep it.")

    if record.status != ImportStatus.DUPLICATE:
        return

    record.status = ImportStatus.QUEUED
    _record_kept_duplicate(session, actor, record)

    if record.role == FileRole.MODEL:
        pipeline.queue_parsing(session, record)
    else:
        session.flush()
        place_attachments(session, actor, record.batch_id)


def cancel_duplicate(session: Session, actor: Actor, record: ImportRecord) -> None:
    """Drops the second hand-in. The record that already has these bytes is not touched."""
    if record.status == ImportStatus.CANCELLED:
        return

    if record.status != ImportStatus.DUPLICATE:
        raise ConflictError("Only a file that is waiting for your choice can be cancelled.")

    record.status = ImportStatus.CANCELLED
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="import.cancelled",
            target_type="import",
            target_id=record.id,
            target_label=record.file_name,
            summary=f"Cancelled the second copy of “{record.file_name}”",
        ),
    )
    session.flush()
    place_attachments(session, actor, record.batch_id)
