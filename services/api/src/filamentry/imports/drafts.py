"""What the owner typed and chose for a file so far, saved after every change."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports.schemas_adding import DraftChangeIn


def change_draft(session: Session, import_id: UUID, change: DraftChangeIn) -> None:
    raise NotImplementedError
