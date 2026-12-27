"""Undoing "Add to library", while nothing else changed the model.

A model that was made for the file goes again. A model that was there gets back every row that the
file changed: ``read_rows`` before and after, ``changed_rows`` in between, ``put_rows_back`` later.
``imports`` uses the same three for its own tables.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, NamedTuple
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Table,
    Text,
    and_,
    cast,
    delete,
    false,
    func,
    inspect,
    literal,
    not_,
    or_,
    select,
    text,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.database import Base
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.library.contracts import TagAppliedBy, TagState
from filamentry.library.deletion import delete_model
from filamentry.library.indexing import reindex
from filamentry.library.models import (
    Alias,
    CollectionMember,
    DeclinedName,
    FitRecord,
    Model,
    ModelFilament,
    ModelFile,
    Part,
    PrintRecord,
    RelatedModels,
    RemovedFile,
    Revision,
    SearchWord,
    SourceLink,
    Tag,
    TagProposal,
    UndoRow,
)
from filamentry.library.records import get_model
from filamentry.library.undo_rows import set_quietly
from filamentry.library.undo_values import part_value, parts_joined, revision_value

# Looking at the model is no change.
_NOT_COMPARED = {"last_opened_at"}
# Moves on with every save, also when what it is about is the same again.
_BOOKKEEPING = frozenset({"version", "updated_at", *_NOT_COMPARED})
# The app suggests tags by itself, and AI may add them by itself. Only a tag that the owner typed or
# decided about is a change of his.
_IS_OWNERS_TAG = not_(
    or_(
        Tag.state == TagState.SUGGESTED,
        and_(
            Tag.state == TagState.ACCEPTED,
            Tag.applied_by.is_not_distinct_from(TagAppliedBy.AUTOMATIC),
            Tag.owner_changed_at.is_(None),
        ),
    )
)


# --- A model that was made for the file -----------------------------------------------------------


def state_of_new_model(session: Session, model_id: UUID) -> str:
    """A fingerprint of everything the library knows about the model, without what the app itself
    suggested since: that goes with the model."""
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
        for table in (
            Alias,
            CollectionMember,
            DeclinedName,
            ModelFilament,
            ModelFile,
            PrintRecord,
            RemovedFile,
            SourceLink,
        )
    ]
    tables.append((Tag, and_(Tag.model_id == model_id, _IS_OWNERS_TAG)))
    tables.append((RelatedModels, _is_related(model_id)))
    known = [_rows_of(session, table, condition) for table, condition in tables]

    return hashlib.sha256(json.dumps(known, default=str).encode()).hexdigest()


def _is_related(model_id: UUID) -> ColumnElement[bool]:
    return or_(RelatedModels.first_id == model_id, RelatedModels.second_id == model_id)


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


# --- Rows as they were ----------------------------------------------------------------------------


@dataclass(frozen=True)
class RowsWanted:
    """Some rows of one table."""

    table: type[Base]
    condition: ColumnElement[bool]
    # Columns that say nothing about the model, besides the bookkeeping.
    not_compared: frozenset[str] = frozenset()
    # Which rows count in ``state_of_rows``. The app may change the others by itself.
    counted: ColumnElement[bool] = field(default_factory=true)
    # Values that only one row may have at a time, or that refer to a row that can go: every old
    # row lets go of them first.
    given_up_first: Mapping[str, Any] = field(default_factory=dict)


class _Row(NamedTuple):
    whole: str
    compared: str
    is_counted: bool


# By the key of the row, as JSON.
type Rows = dict[str, dict[str, _Row]]


def read_rows(session: Session, wanted: Sequence[RowsWanted]) -> Rows:
    """By the name of the table. PostgreSQL writes the rows, so that no number is rounded."""
    session.flush()
    found: Rows = {}

    for one in wanted:
        table = _table_of(one.table)
        whole = func.to_jsonb(table.table_valued())
        ignored = cast(literal(sorted(_BOOKKEEPING | one.not_compared), ARRAY(Text)), ARRAY(Text))
        rows = session.execute(
            select(
                *(cast(column, Text) for column in table.primary_key),
                cast(whole, Text),
                cast(whole.op("-")(ignored), Text),
                one.counted,
            ).where(one.condition)
        )
        found[one.table.__tablename__] = {
            json.dumps(list(row[:-3])): _Row(row[-3], row[-2], bool(row[-1])) for row in rows
        }

    return found


def state_of_rows(rows: Rows) -> str:
    """A fingerprint of what the rows say."""
    compared = {
        table: {key: row.compared for key, row in found.items() if row.is_counted}
        for table, found in rows.items()
    }

    return hashlib.sha256(json.dumps(compared, sort_keys=True).encode()).hexdigest()


# The name of a table, the key of a row, and the row as it was. None: it was not there.
type RowBefore = tuple[str, list[str], str | None]


def changed_rows(before: Rows, after: Rows) -> list[RowBefore]:
    changes: list[RowBefore] = []

    for table, rows in after.items():
        old = before[table]
        changes += [(table, json.loads(key), None) for key in rows.keys() - old.keys()]
        changes += [
            (table, json.loads(key), row.whole)
            for key, row in old.items()
            if key not in rows or rows[key].compared != row.compared
        ]

    return changes


def put_rows_back(
    session: Session, wanted: Sequence[RowsWanted], changes: Sequence[RowBefore]
) -> None:
    """``wanted``: the tables, with the ones that others refer to first.

    The caller holds the locks, and knows that nothing changed the rows since.
    """
    session.flush()

    # First of all: an old row can refer to a new one, such as a plate to the project it got.
    for one in wanted:
        for key, before in _changes_of(one, changes):
            if before is not None and one.given_up_first:
                session.execute(_at(update(one.table), one.table, key).values(**one.given_up_first))

    for one in reversed(wanted):
        for key, before in _changes_of(one, changes):
            if before is None:
                session.execute(_at(delete(one.table), one.table, key))

    for one in wanted:
        for _, before in _changes_of(one, changes):
            if before is not None:
                session.execute(_put_back_statement(one), {"row": before, "now": utc_now()})

    session.expire_all()


def _changes_of(
    one: RowsWanted, changes: Sequence[RowBefore]
) -> list[tuple[list[str], str | None]]:
    return [(key, before) for table, key, before in changes if table == one.table.__tablename__]


def _table_of(row: type[Base]) -> Table:
    table = row.__table__

    if not isinstance(table, Table):
        raise TypeError("Only for rows of a table.")

    return table


def _at(statement: Any, table: type[Base], key: Sequence[str]) -> Any:
    """The row with this key."""
    columns = _table_of(table).primary_key

    return statement.where(
        and_(
            *(
                column == column.type.python_type(value)
                for column, value in zip(columns, key, strict=True)
            )
        )
    )


def _put_back_statement(one: RowsWanted) -> Any:
    """Writes the whole row, also when it is gone by now. A version only ever goes up, so that a
    form that was open in between is still out of date."""
    table = _table_of(one.table)
    keys = ", ".join(f'"{column.name}"' for column in table.primary_key)
    values = []

    for column in table.columns:
        name = column.name

        if name == "version":
            values.append(f'"version" = "{table.name}"."version" + 1')
        elif name == "updated_at":
            values.append('"updated_at" = :now')
        elif not column.primary_key and name not in _BOOKKEEPING | one.not_compared:
            values.append(f'"{name}" = excluded."{name}"')

    # Only names from the table definitions; the row itself is a parameter.
    return text(
        f'INSERT INTO "{table.name}" '  # noqa: S608
        f'SELECT * FROM jsonb_populate_record(NULL::"{table.name}", CAST(:row AS jsonb)) '
        f"ON CONFLICT ({keys}) DO " + (f"UPDATE SET {', '.join(values)}" if values else "NOTHING")
    )


# --- A model that was there -----------------------------------------------------------------------


def rows_of_model(session: Session, model_id: UUID) -> Rows:
    """Everything the library knows about the model."""
    return read_rows(session, _tables_of(model_id))


def put_model_back(session: Session, model_id: UUID, changes: Sequence[RowBefore]) -> None:
    """The model as it was before a file joined it.

    The caller checked with ``state_of_rows`` that nothing else changed since, and holds the lock
    on the model. The bytes of the file stay as long as somebody holds them.
    """
    # The index can name a part that goes. It is made again right after.
    session.execute(delete(SearchWord).where(SearchWord.model_id == model_id))
    put_rows_back(session, _tables_of(model_id), changes)
    reindex(session, model_id)


def values_of(model_id: UUID, changes: Sequence[RowBefore]) -> list[str]:
    """What the entries about these rows say that they changed (``undo_values.py``). None of them
    can be undone by itself once all of it was put back."""
    found = []

    for table, key, before in changes:
        if table == Part.__tablename__:
            fields = ("name", "quantity", "kind", "archived", "preferred", "revisions")
            found += [part_value(UUID(key[0]), field) for field in fields]

            if before is None:
                found.append(parts_joined(model_id))
        elif table == Revision.__tablename__:
            found += [revision_value(UUID(key[0]), field) for field in ("archived", "unused")]

    return found


def _tables_of(model_id: UUID) -> list[RowsWanted]:
    parts = select(Part.id).where(Part.model_id == model_id)
    revisions = select(Revision.id).where(Revision.part_id.in_(parts))
    of_model = [
        RowsWanted(table, table.model_id == model_id)
        for table in (
            Alias,
            CollectionMember,
            ModelFilament,
            PrintRecord,
            RemovedFile,
            SourceLink,
            # Of the entries that adding the file wrote: those can't be undone one by one then.
            UndoRow,
        )
    ]

    return [
        RowsWanted(Model, Model.id == model_id),
        RowsWanted(Part, Part.model_id == model_id),
        RowsWanted(Revision, Revision.part_id.in_(parts), given_up_first={"preferred_at": None}),
        RowsWanted(FitRecord, FitRecord.revision_id.in_(revisions)),
        RowsWanted(
            ModelFile,
            ModelFile.model_id == model_id,
            # Whether a file is in its folder is noted without the lock on the model.
            not_compared=frozenset({"missing_since"}),
            given_up_first={"is_cover": False},
        ),
        *of_model,
        RowsWanted(Tag, Tag.model_id == model_id, counted=_IS_OWNERS_TAG),
        # His decision shows in the tag.
        RowsWanted(TagProposal, TagProposal.model_id == model_id, counted=false()),
        RowsWanted(RelatedModels, _is_related(model_id)),
    ]
