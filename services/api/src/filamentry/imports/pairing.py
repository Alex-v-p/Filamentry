"""Which files of one drop belong together, so that they are one import."""

from uuid import UUID

from sqlalchemy.orm import Session


def keep_apart(session: Session, import_id: UUID) -> None:
    raise NotImplementedError
