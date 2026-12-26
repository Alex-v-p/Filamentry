"""Letting stored bytes go once no import, model or hold needs them any more."""

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports.contracts import ImportStatus
from filamentry.imports.models import ImportRecord
from filamentry.library import service as library


def remove_unused(session: Session, stored_file_ids: Iterable[UUID]) -> None:
    """Call it after the rows and holds that used them are gone."""
    session.flush()

    # In one order, so that two clean-ups never wait for each other in a circle.
    for stored_file_id in sorted(set(stored_file_ids)):
        library.remove_unused(session, stored_file_id, is_needed=_is_needed)


def _is_needed(session: Session, stored_file_id: UUID) -> bool:
    """An import of the first upload form or of a watched folder has no hold on its file.

    The file of an added import is one of its model, which the library knows by itself.
    """
    found = session.scalar(
        select(ImportRecord.id)
        .where(
            ImportRecord.stored_file_id == stored_file_id,
            ImportRecord.status != ImportStatus.DONE,
        )
        .limit(1)
    )

    return found is not None
