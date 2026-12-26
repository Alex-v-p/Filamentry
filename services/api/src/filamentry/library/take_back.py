"""Undoing "Add to library": the new model goes again, while nothing else changed it."""

import hashlib
import json
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, inspect, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.database import Base
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.library.deletion import delete_model
from filamentry.library.models import (
    Alias,
    CollectionMember,
    FitRecord,
    Model,
    ModelFile,
    Part,
    PrintRecord,
    Revision,
    SourceLink,
    Tag,
)
from filamentry.library.records import get_model
from filamentry.library.undo_rows import set_quietly

# Looking at the model is no change.
_NOT_COMPARED = {"last_opened_at"}


def state_of_new_model(session: Session, model_id: UUID) -> str:
    """A fingerprint of everything the library knows about the model."""
    session.flush()
    parts = select(Part.id).where(Part.model_id == model_id)
    revisions = select(Revision.id).where(Revision.part_id.in_(parts))
    tables: list[tuple[type[Base], ColumnElement[bool]]] = [
        (Model, Model.id == model_id),
        (Part, Part.model_id == model_id),
        (Revision, Revision.part_id.in_(parts)),
        (FitRecord, FitRecord.revision_id.in_(revisions)),
    ]
    tables += [
        (table, table.model_id == model_id)
        for table in (Alias, CollectionMember, ModelFile, PrintRecord, SourceLink, Tag)
    ]
    known = [_rows_of(session, table, condition) for table, condition in tables]

    return hashlib.sha256(json.dumps(known, default=str).encode()).hexdigest()


def _rows_of(
    session: Session, table: type[Base], condition: ColumnElement[bool]
) -> list[list[Any]]:
    mapper = inspect(table)
    columns = [column for column in mapper.columns if column.key not in _NOT_COMPARED]
    rows = session.execute(select(*columns).where(condition).order_by(*mapper.primary_key))

    return [[table.__tablename__, *row] for row in rows]


def take_back_new_model(
    session: Session, actor: Actor, model_id: UUID, *, known_state: str
) -> None:
    """Refused with 409 ``changed_since_added`` when the state isn't ``known_state`` any more.

    The caller first removes what its own module holds about the model, and keeps the bytes with a
    hold. A plan or a running print is up to the caller too: the library knows of neither.
    """
    try:
        model = get_model(session, model_id, lock=True)
    except NotFoundError:
        raise _changed() from None

    if state_of_new_model(session, model.id) != known_state:
        raise _changed()

    # Only an archived model can be deleted. Nobody sees this one archived.
    set_quietly(session, model.id, archived_at=model.created_at)
    session.refresh(model)
    delete_model(session, actor, model.id)


def _changed() -> ConflictError:
    return ConflictError(
        "This model was changed after it was added, so adding it can't be undone.",
        code="changed_since_added",
    )
