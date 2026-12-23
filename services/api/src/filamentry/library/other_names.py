"""The other names of models, one by one."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.library.contracts import OtherName, SavedChange


def list_other_names(session: Session, *, limit: int, offset: int) -> tuple[list[OtherName], int]:
    raise NotImplementedError


def add_other_name(session: Session, actor: Actor, model_id: UUID, name: str) -> SavedChange:
    raise NotImplementedError


def rename_other_name(
    session: Session, actor: Actor, name_id: UUID, name: str, *, version: int
) -> SavedChange:
    raise NotImplementedError


def merge_other_names(session: Session, actor: Actor, name_id: UUID, into_id: UUID) -> SavedChange:
    raise NotImplementedError


def delete_other_name(session: Session, actor: Actor, name_id: UUID) -> SavedChange:
    raise NotImplementedError
