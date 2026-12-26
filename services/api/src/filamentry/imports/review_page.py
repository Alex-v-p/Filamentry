"""What the page of one file on its way in shows."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports.schemas_adding import ImportDetailOut


def detail(session: Session, import_id: UUID) -> ImportDetailOut:
    raise NotImplementedError
