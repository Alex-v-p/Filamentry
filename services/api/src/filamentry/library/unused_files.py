"""Letting go of stored bytes, and removing the ones that nothing uses any more."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from filamentry.core.jobs import enqueue
from filamentry.library.models import Derivative, FileFacts, FileHold, ModelFile, StoredFile
from filamentry.library.originals import REMOVE_JOB, _lock_id


def release_file(session: Session, holder_type: str, holder_id: UUID) -> None:
    """The record of another module doesn't use its file any more. See ``hold_file``."""
    session.execute(
        delete(FileHold).where(FileHold.holder_type == holder_type, FileHold.holder_id == holder_id)
    )


def remove_unused(
    session: Session,
    stored_file_id: UUID,
    *,
    is_needed: Callable[[Session, UUID], bool] = lambda session, stored_file_id: False,
) -> bool:
    """Deletes the file unless a model or a hold uses it. Returns whether it did.

    ``is_needed`` is asked under the lock, for records of the caller that have no hold.

    The lock is the one that ``store_file`` shares until its transaction ends. So either that upload
    is stored first, with its own hold, and the file stays; or it waits for this transaction and
    writes a new record. The bytes go by a job after the commit, which looks once more: a crash in
    between leaves bytes, never a record without them.
    """
    sha256 = session.scalar(select(StoredFile.sha256).where(StoredFile.id == stored_file_id))

    if sha256 is None:
        return False

    session.flush()
    session.execute(select(func.pg_advisory_xact_lock(_lock_id(sha256))))

    if _is_used(session, stored_file_id) or is_needed(session, stored_file_id):
        return False

    derived = session.scalars(
        select(Derivative.path).where(Derivative.stored_file_id == stored_file_id)
    ).all()
    enqueue(session, REMOVE_JOB, {"sha256": sha256, "derived": list(derived)})

    for table in (Derivative, FileFacts):
        session.execute(delete(table).where(table.stored_file_id == stored_file_id))

    session.execute(delete(StoredFile).where(StoredFile.id == stored_file_id))

    return True


def _is_used(session: Session, stored_file_id: UUID) -> bool:
    return any(
        session.scalar(
            select(table.stored_file_id).where(table.stored_file_id == stored_file_id).limit(1)
        )
        is not None
        for table in (ModelFile, FileHold)
    )
