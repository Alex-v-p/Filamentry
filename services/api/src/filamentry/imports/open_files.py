"""Files of imports that are still open: in no model yet, and shown on a page all the same."""

from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.orm import Session

from filamentry.imports import pipeline
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.models import ImportRecord
from filamentry.library.contracts import FileRole

_OPEN = (ImportStatus.QUEUED, ImportStatus.PARSING, ImportStatus.READY, ImportStatus.FAILED)


def _is_open() -> ColumnElement[bool]:
    """Files that were just discarded are left out: they have no page any more."""
    return and_(
        ImportRecord.waits_for_owner,
        ImportRecord.status.in_(_OPEN),
        ImportRecord.gone_at.is_(None),
    )


def awaits_pictures(session: Session, stored_file_id: UUID) -> bool:
    """Whether a preview and a thumbnail of this file are still to come."""
    waiting = session.scalars(
        select(ImportRecord).where(
            _is_open(),
            ImportRecord.stored_file_id == stored_file_id,
            ImportRecord.role.in_([FileRole.MODEL, FileRole.IMAGE]),
        )
    ).all()

    return any(not _has_none(one) for one in waiting)


def _has_none(record: ImportRecord) -> bool:
    """The reader said that it couldn't draw the file."""
    problems = (record.found or {}).get("problems") or ()

    return any(one["code"] in pipeline.PICTURE_PROBLEMS for one in problems)


def stored_files(session: Session) -> frozenset[UUID]:
    """Their previews are never cleared (D9). Nor are those of a discarded or a replaced file while
    that can still be undone."""
    open_ones = session.execute(
        select(ImportRecord.stored_file_id, ImportRecord.replaced_file).where(
            ImportRecord.waits_for_owner, ImportRecord.status != ImportStatus.DONE
        )
    )
    found: set[UUID] = set()

    for stored_file_id, replaced in open_ones:
        found.add(stored_file_id)

        if replaced:
            found.add(UUID(replaced["stored_file_id"]))

    return frozenset(found)


def names_to_draw(session: Session, stored_file_ids: set[UUID]) -> list[tuple[UUID, str]]:
    """Of these files the ones that the reader opened for an open import, with a name for each."""
    rows = session.execute(
        select(ImportRecord.stored_file_id, func.min(ImportRecord.file_name))
        .where(
            _is_open(),
            ImportRecord.role == FileRole.MODEL,
            ImportRecord.status == ImportStatus.READY,
            ImportRecord.stored_file_id.in_(stored_file_ids),
        )
        .group_by(ImportRecord.stored_file_id)
        .order_by(ImportRecord.stored_file_id)
    )

    return [(stored_file_id, name) for stored_file_id, name in rows]


def folders_of(stored_file_ids: frozenset[UUID]) -> frozenset[str]:
    """Where their derived files are, below the derived folder: the light and the full version."""
    names = {f"imports/{prefix}{one}" for one in stored_file_ids for prefix in ("", "full-")}

    return frozenset(names)
