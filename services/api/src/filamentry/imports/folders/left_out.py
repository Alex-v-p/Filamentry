"""What a watched folder doesn't offer again ("Left out" in D3).

Remembered by content and not by name, so moving or renaming a file changes nothing, and other
content is a new file. A file over the size limit is never read, so its place, size and time of
change stand for its content.
"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

from sqlalchemy import and_, delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.core.settings import get_settings
from filamentry.imports import history
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.discarding import KEEP_WAITING, UNDO_S
from filamentry.imports.folder_reading import content_hash
from filamentry.imports.folders import history_words
from filamentry.imports.folders.models import LeftOutFile
from filamentry.imports.folders.schemas import LeftOutReason
from filamentry.imports.gate import RefusalCode, Refused
from filamentry.imports.intake import safe_name
from filamentry.imports.models import ImportRecord, TurnedDownFile, WatchedFile
from filamentry.imports.watched_known import import_of
from filamentry.imports.watched_moves import DROPPED
from filamentry.imports.watched_scope import is_in, request_check
from filamentry.imports.watched_states import FileState
from filamentry.library import service as library

# "Undo" of discarding can still come, and then the file isn't left out.
_AFTER_UNDO = timedelta(seconds=UNDO_S + 5)


def is_left_out(session: Session, folder_id: UUID, sha256: str) -> bool:
    found = select(LeftOutFile.id).where(
        LeftOutFile.folder_id == folder_id, LeftOutFile.sha256 == sha256
    )

    return session.scalar(found) is not None


def remember(
    session: Session, folder_id: UUID, row: WatchedFile, sha256: str | None, reason: LeftOutReason
) -> bool:
    """False when this content was remembered already."""
    is_same_content = (
        LeftOutFile.sha256 == sha256
        if sha256 is not None
        else and_(LeftOutFile.sha256.is_(None), LeftOutFile.path == row.path)
    )
    known = session.scalar(
        select(LeftOutFile).where(LeftOutFile.folder_id == folder_id, is_same_content)
    )

    if known is not None:
        is_same = sha256 is not None or (known.size_bytes, known.mtime_ns) == (
            row.size_bytes,
            row.mtime_ns,
        )

        if is_same:
            return False

        session.delete(known)
        session.flush()

    added = session.scalar(
        insert(LeftOutFile)
        .values(
            id=new_id(),
            created_at=utc_now(),
            folder_id=folder_id,
            sha256=sha256,
            path=row.path,
            size_bytes=row.size_bytes,
            mtime_ns=row.mtime_ns,
            reason=reason,
            is_gone=row.is_gone,
        )
        .on_conflict_do_nothing()
        .returning(LeftOutFile.id)
    )

    return added is not None


def turn_down(session: Session, root: Path, row: WatchedFile, refusal: Refused) -> None:
    """One row in "All imports", and not again at every check."""
    if row.folder_id is None:
        return

    is_too_big = refusal.reason is RefusalCode.TOO_BIG
    sha256 = None if is_too_big else content_hash(root, row.path)
    reason = LeftOutReason.TOO_BIG if is_too_big else LeftOutReason.TURNED_DOWN

    # What it holds now, unless its place belongs to a file of the library.
    if row.model_file_id is None:
        row.sha256 = sha256
        row.stored_file_id = None

    if not remember(session, row.folder_id, row, sha256, reason):
        return

    session.add(
        TurnedDownFile(
            folder_id=row.folder_id,
            file_name=safe_name(row.path),
            code=refusal.reason,
            limit=refusal.limit,
            measured=refusal.measured,
        )
    )


# --- Before and after a check ---------------------------------------------------------------------


def look_again_at_fitting(session: Session, folder_id: UUID) -> None:
    """The size limit was raised: files that fit now are new files."""
    limit = get_settings().max_upload_bytes
    fitting = session.scalars(
        select(LeftOutFile).where(
            LeftOutFile.folder_id == folder_id,
            LeftOutFile.reason == LeftOutReason.TOO_BIG,
            LeftOutFile.size_bytes <= limit,
        )
    ).all()

    for one in fitting:
        session.execute(
            update(WatchedFile)
            .where(
                is_in(folder_id),
                WatchedFile.path == one.path,
                WatchedFile.state == FileState.SKIPPED,
            )
            .values(state=FileState.OBSERVED, note=None)
        )
        session.delete(one)


def settle(session: Session, folder_id: UUID, now: datetime) -> None:
    """Call with the folder locked. Safe to repeat."""
    session.flush()
    _remember_dropped(session, folder_id, now)
    _remember_removed(session, folder_id)
    _look_again_at_copies(session, folder_id)
    session.flush()
    _note_places(session, folder_id)


def _remember_dropped(session: Session, folder_id: UUID, now: datetime) -> None:
    """Imports that the owner discarded, or that waited for 90 days."""
    dropped = session.scalars(
        select(ImportRecord).where(
            ImportRecord.folder_id == folder_id,
            ImportRecord.status.in_(DROPPED),
            ImportRecord.gone_at < now - _AFTER_UNDO,
        )
    ).all()

    for record in dropped:
        rows = _rows_with(session, folder_id, record.stored_file_id)

        if not rows:
            continue

        if record.status == ImportStatus.CANCELLED:
            reason = LeftOutReason.CANCELLED
        elif record.gone_at is not None and record.gone_at - record.created_at >= KEEP_WAITING:
            reason = LeftOutReason.WAITED_90_DAYS
        elif rows[0].model_file_id is not None:
            # "Ignore" on a change: the library keeps the version it has.
            reason = LeftOutReason.IGNORED
        else:
            reason = LeftOutReason.DISCARDED

        _leave_out(session, folder_id, rows, reason)


def _rows_with(session: Session, folder_id: UUID, stored_file_id: UUID) -> Sequence[WatchedFile]:
    return session.scalars(
        select(WatchedFile)
        .where(
            is_in(folder_id),
            WatchedFile.stored_file_id == stored_file_id,
            WatchedFile.sha256.is_not(None),
        )
        .order_by(WatchedFile.is_displaced, WatchedFile.path)
    ).all()


def _leave_out(
    session: Session, folder_id: UUID, rows: Sequence[WatchedFile], reason: LeftOutReason
) -> None:
    remember(session, folder_id, rows[0], rows[0].sha256, reason)

    for row in rows:
        if row.model_file_id is None:
            row.state = FileState.LEFT_OUT
            row.stored_file_id = None


def _remember_removed(session: Session, folder_id: UUID) -> None:
    """The same for an import whose row was cleaned up before this check could see it."""
    has_import = exists().where(ImportRecord.stored_file_id == WatchedFile.stored_file_id)
    left_behind = session.scalars(
        select(WatchedFile).where(
            is_in(folder_id),
            WatchedFile.state == FileState.IMPORTED,
            WatchedFile.model_file_id.is_(None),
            WatchedFile.stored_file_id.is_not(None),
            WatchedFile.sha256.is_not(None),
            ~has_import,
        )
    ).all()

    for row in left_behind:
        _leave_out(session, folder_id, [row], LeftOutReason.DISCARDED)


def _look_again_at_copies(session: Session, folder_id: UUID) -> None:
    """A copy of something that the app no longer has is a file like any other."""
    copies: defaultdict[UUID, list[WatchedFile]] = defaultdict(list)

    for row in session.scalars(
        select(WatchedFile).where(
            is_in(folder_id),
            WatchedFile.state == FileState.DUPLICATE,
            WatchedFile.model_file_id.is_(None),
            ~WatchedFile.is_gone,
        )
    ):
        if row.stored_file_id is not None:
            copies[row.stored_file_id].append(row)

    for stored_file_id, rows in copies.items():
        if import_of(session, stored_file_id, None) is not None:
            continue

        for row in rows:
            is_known = row.sha256 is not None and is_left_out(session, folder_id, row.sha256)
            row.state = FileState.LEFT_OUT if is_known else FileState.OBSERVED
            row.stored_file_id = None
            row.model_id = None
            row.note = None

            if not is_known:
                row.sha256 = None


def _note_places(session: Session, folder_id: UUID) -> None:
    """Where each of them is now, and whether it can be brought back."""
    by_content: defaultdict[str, list[str]] = defaultdict(list)
    by_place = {}

    for row in session.scalars(
        select(WatchedFile)
        .where(is_in(folder_id), ~WatchedFile.is_gone, ~WatchedFile.is_displaced)
        .order_by(WatchedFile.path)
    ):
        by_place[row.path] = (row.size_bytes, row.mtime_ns)

        if row.sha256 is not None:
            by_content[row.sha256].append(row.path)

    for one in session.scalars(select(LeftOutFile).where(LeftOutFile.folder_id == folder_id)):
        if one.sha256 is None:
            one.is_gone = by_place.get(one.path) != (one.size_bytes, one.mtime_ns)
            continue

        places = by_content[one.sha256]
        one.is_gone = not places

        if places and one.path not in places:
            one.path = places[0]


# --- The page of the folder -----------------------------------------------------------------------


def count(session: Session, folder_id: UUID) -> int:
    of_folder = select(func.count()).select_from(LeftOutFile)

    return session.scalar(of_folder.where(LeftOutFile.folder_id == folder_id)) or 0


def newest(session: Session, folder_id: UUID, *, limit: int, offset: int) -> Sequence[LeftOutFile]:
    return session.scalars(
        select(LeftOutFile)
        .where(LeftOutFile.folder_id == folder_id)
        .order_by(LeftOutFile.created_at.desc(), LeftOutFile.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()


def bring_back(session: Session, actor: Actor, folder_id: UUID, left_out_id: UUID) -> None:
    """The next check, which comes right away, makes it an import again."""
    one = session.get(LeftOutFile, left_out_id, with_for_update=True)

    if one is None or one.folder_id != folder_id:
        raise NotFoundError("This file isn't left out any more.")

    if one.is_gone:
        raise ConflictError("This file isn't in the folder any more.", code="file_gone")

    has_content = (
        WatchedFile.path == one.path if one.sha256 is None else WatchedFile.sha256 == one.sha256
    )
    rows = session.scalars(
        select(WatchedFile).where(
            is_in(folder_id), has_content, ~WatchedFile.is_displaced, ~WatchedFile.is_gone
        )
    ).all()

    if one.sha256 is not None:
        _let_go_of_dropped(session, folder_id, one.sha256)

    for row in rows:
        row.state = FileState.OBSERVED
        row.sha256 = None
        row.stored_file_id = None
        row.note = None

    session.execute(delete(LeftOutFile).where(LeftOutFile.id == one.id))
    request_check(session, folder_id, utc_now())
    words = history_words.brought_back(safe_name(one.path))
    history.log(
        session,
        actor,
        "import.brought_back",
        words.sentence,
        words.detail,
        target_type="watched_folder",
    )


def _let_go_of_dropped(session: Session, folder_id: UUID, sha256: str) -> None:
    """The discarded import can still be there for a moment, and must not leave it out again."""
    dropped = session.scalars(
        select(ImportRecord)
        .where(ImportRecord.folder_id == folder_id, ImportRecord.status.in_(DROPPED))
        .order_by(ImportRecord.id)
        .with_for_update()
    ).all()

    for record in dropped:
        # Stored bytes are named after their content.
        if library.stored_file_path(session, record.stored_file_id).name == sha256:
            record.folder_id = None
            record.watched_path = None
