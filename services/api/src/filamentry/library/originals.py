"""Removing the bytes of originals that no record uses any more.

A job does it after the deletion is stored: a deletion that rolls back must never have lost a file.
"""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.core.database import unit_of_work
from filamentry.core.jobs import JobContext
from filamentry.library import storage
from filamentry.library.models import Derivative, StoredFile

REMOVE_JOB = "library.remove_original"


def _lock_id(sha256: str) -> Any:
    return func.hashtextextended(f"original:{sha256}", 0)


def hold_bytes(session: Session, sha256: str) -> None:
    """Keeps the job from removing these bytes until this transaction stored its record."""
    session.execute(select(func.pg_advisory_xact_lock_shared(_lock_id(sha256))))


def remove_job(context: JobContext, payload: dict[str, Any]) -> None:
    """Safe to run twice, and does nothing when the same file was added again meanwhile."""
    sha256 = payload["sha256"]

    with unit_of_work(context.session_factory) as session:
        session.execute(select(func.pg_advisory_xact_lock(_lock_id(sha256))))

        if session.scalar(select(StoredFile.id).where(StoredFile.sha256 == sha256)) is None:
            storage.original_path(sha256).unlink(missing_ok=True)

        for path in payload["derived"]:
            if session.scalar(select(Derivative.id).where(Derivative.path == path)) is None:
                storage.derived_path(path).unlink(missing_ok=True)
