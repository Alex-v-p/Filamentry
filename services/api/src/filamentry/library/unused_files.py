"""Letting go of stored bytes, and removing the ones that nothing uses any more."""

from uuid import UUID

from sqlalchemy.orm import Session


def release_file(session: Session, holder_type: str, holder_id: UUID) -> None:
    """The record of another module doesn't use its file any more. See ``hold_file``."""
    raise NotImplementedError


def remove_unused(session: Session, stored_file_id: UUID) -> bool:
    """Deletes the file unless something uses it. Returns whether it did."""
    raise NotImplementedError
