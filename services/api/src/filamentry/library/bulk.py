"""One change of several models. It is one entry, found from every model that it changed."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.library.contracts import BulkResult


def bulk_tags(
    session: Session,
    actor: Actor,
    model_ids: Sequence[UUID],
    add: Sequence[str],
    remove: Sequence[str],
) -> BulkResult:
    raise NotImplementedError


def bulk_collections(
    session: Session,
    actor: Actor,
    model_ids: Sequence[UUID],
    add: Sequence[UUID],
    remove: Sequence[UUID],
) -> BulkResult:
    raise NotImplementedError


def bulk_favourites(
    session: Session, actor: Actor, model_ids: Sequence[UUID], favourite: bool
) -> BulkResult:
    raise NotImplementedError


def bulk_archive(
    session: Session, actor: Actor, model_ids: Sequence[UUID], archived: bool
) -> BulkResult:
    raise NotImplementedError
