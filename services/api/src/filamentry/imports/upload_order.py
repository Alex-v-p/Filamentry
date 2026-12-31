"""Which file is newer: the one that was uploaded later, whenever its questions were answered.

IDs rise with time. A project gets its ID when its file is stored, and that can wait for an answer,
so project IDs say nothing about the age of a file.
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports.models import ImportRecord, SlicerProject

_BEFORE_ALL = UUID(int=0)


def went_on_since(session: Session, project: SlicerProject, record: ImportRecord) -> bool:
    """Whether a file with shapes that was uploaded after this one already changed the project.

    An older file then stands beside it: a late answer takes nothing back.
    """
    newest = _newest_uploads(session, [project]).get(project.id, _BEFORE_ALL)

    return newest > _uploaded(record)


def in_upload_order(session: Session, projects: Sequence[SlicerProject]) -> list[SlicerProject]:
    """The project with the newest file last. One without shapes comes before the others."""
    newest = _newest_uploads(session, projects)

    return sorted(projects, key=lambda project: (newest.get(project.id, _BEFORE_ALL), project.id))


def _newest_uploads(session: Session, projects: Sequence[SlicerProject]) -> dict[UUID, UUID]:
    """Per project its newest file with shapes. A slice only adds figures to what is there."""
    records = session.scalars(
        select(ImportRecord).where(
            ImportRecord.project_id.in_([project.id for project in projects]),
            ImportRecord.found.is_not(None),
        )
    )
    newest: dict[UUID, UUID] = {}

    for record in records:
        if record.project_id and (record.found or {}).get("geometry") is not None:
            uploaded = max(_uploaded(record), newest.get(record.project_id, _BEFORE_ALL))
            newest[record.project_id] = uploaded

    return newest


def _uploaded(record: ImportRecord) -> UUID:
    """A watched file that was saved again while it waited keeps its record, but is read again."""
    if record.source == "watched" and record.job_id is not None:
        return max(record.id, record.job_id)

    return record.id
