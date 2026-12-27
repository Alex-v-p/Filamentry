"""What a change did to the library's rows, kept so that an undo puts back exactly what was there.

A change reads the rows it may touch before it starts (``rows_of``) and hands them to
``records.log``. That reads them again and stores the difference beside the entry. An undo writes
the old values back, after checking that the present ones are still those the entry left.
"""

from collections.abc import Collection as SomeOf
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Date, DateTime, Numeric, Uuid, inspect, select, update
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import KeyedColumnElement

from filamentry.core.clock import utc_now
from filamentry.core.database import Base, UtcDateTime
from filamentry.library.models import (
    Alias,
    Collection,
    CollectionMember,
    FitRecord,
    Model,
    ModelFile,
    Part,
    RelatedModels,
    Revision,
    SavedSearch,
    SourceLink,
    Tag,
    TagName,
    TagProposal,
    UndoRow,
)

# Bookkeeping: an undo moves these on instead of putting them back.
_NEVER_KEPT = {"version", "updated_at", "last_opened_at", "last_used_at"}

type Values = dict[str, Any]


@dataclass(frozen=True)
class _Table:
    row: type[Base]
    # How to find the rows of a model. None: only by their own ID.
    model_id: ColumnElement[UUID] | None = None
    # A part or revision that was added is archived by an undo: others may refer to it.
    is_archived_instead_of_deleted: bool = False

    @property
    def columns(self) -> list[KeyedColumnElement[Any]]:
        return [one for one in self.row.__table__.columns if one.name not in _NEVER_KEPT]

    @property
    def key(self) -> tuple[str, ...]:
        return tuple(one.name for one in inspect(self.row).primary_key)


# In an order in which rows can be added: what others refer to comes first.
TABLES: Mapping[str, _Table] = {
    "collection": _Table(Collection),
    "tag_name": _Table(TagName),
    "saved_search": _Table(SavedSearch),
    "model": _Table(Model, Model.__table__.c.id),
    "alias": _Table(Alias, Alias.__table__.c.model_id),
    "member": _Table(CollectionMember, CollectionMember.__table__.c.model_id),
    "tag": _Table(Tag, Tag.__table__.c.model_id),
    "tag_proposal": _Table(TagProposal, TagProposal.__table__.c.model_id),
    "link": _Table(SourceLink, SourceLink.__table__.c.model_id),
    "part": _Table(Part, Part.__table__.c.model_id, is_archived_instead_of_deleted=True),
    "revision": _Table(Revision, Part.__table__.c.model_id, is_archived_instead_of_deleted=True),
    "fit_record": _Table(FitRecord, Part.__table__.c.model_id),
    "file": _Table(ModelFile, ModelFile.__table__.c.model_id),
    # Found from the first of the two.
    "related": _Table(RelatedModels, RelatedModels.__table__.c.first_id),
}

# These have a lock of their own; the rows of a model are covered by the lock on the model.
_LOCKED_BY_THEMSELVES = ("collection", "tag_name", "saved_search")

# What a change of several models can touch, so that it doesn't read everything about all of them.
TAG_ROWS = ("tag", "tag_proposal")
COLLECTION_ROWS = ("member",)
MODEL_ROWS = ("model",)
FILE_ROWS = ("file",)
RELATED_ROWS = ("related",)
_ALL_OF_A_MODEL = tuple(name for name, table in TABLES.items() if table.model_id is not None)


@dataclass(frozen=True)
class RowKey:
    table: str
    key: tuple[str, ...]


@dataclass(frozen=True)
class RowChange:
    """One row, before and after. None: the row wasn't there. Else only the changed columns."""

    row: RowKey
    model_id: UUID | None
    before: Values | None
    after: Values | None

    @property
    def reversed(self) -> RowChange:
        return RowChange(self.row, self.model_id, self.after, self.before)


@dataclass(frozen=True)
class Rows:
    """The rows as they were at one moment, and which ones to look at again."""

    model_ids: tuple[UUID, ...]
    tables: tuple[str, ...]
    named: Mapping[str, tuple[UUID, ...]]
    values: Mapping[RowKey, Values] = field(default_factory=dict)
    model_of: Mapping[RowKey, UUID | None] = field(default_factory=dict)


def rows_of(
    session: Session,
    model_ids: Iterable[UUID] = (),
    *,
    tables: Sequence[str] = _ALL_OF_A_MODEL,
    collections: Sequence[UUID] = (),
    tag_names: Sequence[UUID] = (),
    saved_searches: Sequence[UUID] = (),
) -> Rows:
    """Read this under the lock that the change holds, and before it changes anything.

    A row that is about to be added is named by the ID it will get.
    """
    named = {
        "collection": tuple(collections),
        "tag_name": tuple(tag_names),
        "saved_search": tuple(saved_searches),
    }

    return _read(session, Rows(tuple(model_ids), tuple(tables), named))


def _read(session: Session, wanted: Rows) -> Rows:
    values: dict[RowKey, Values] = {}
    model_of: dict[RowKey, UUID | None] = {}

    for name, table in TABLES.items():
        columns = table.columns
        owner = table.model_id

        if owner is not None and name in wanted.tables and wanted.model_ids:
            query = select(owner.label("owner_id"), *columns).where(owner.in_(wanted.model_ids))
        elif wanted.named.get(name):
            own_id = table.row.__table__.c.id
            query = select(own_id.label("owner_id"), *columns).where(own_id.in_(wanted.named[name]))
        else:
            continue

        if name == "revision":
            query = query.join(Part.__table__, Part.__table__.c.id == Revision.__table__.c.part_id)
        elif name == "fit_record":
            query = query.join(
                Revision.__table__, Revision.__table__.c.id == FitRecord.__table__.c.revision_id
            ).join(Part.__table__, Part.__table__.c.id == Revision.__table__.c.part_id)

        for owner_id, *found in session.execute(query):
            row = {
                column.name: to_json(value) for column, value in zip(columns, found, strict=True)
            }
            key = RowKey(name, tuple(str(row[one]) for one in table.key))
            values[key] = row
            model_of[key] = None if owner is None else owner_id

    return Rows(wanted.model_ids, wanted.tables, wanted.named, values, model_of)


def changes_since(session: Session, before: Rows) -> list[RowChange]:
    after = _read(session, before)
    changes = []

    for key in before.values.keys() | after.values.keys():
        old, new = before.values.get(key), after.values.get(key)

        if old == new:
            continue

        if old is not None and new is not None:
            changed = [column for column in new if old[column] != new[column]]
            old = {column: old[column] for column in changed}
            new = {column: new[column] for column in changed}
        elif new is not None and TABLES[key.table].is_archived_instead_of_deleted:
            # An archived revision can't be the one that was chosen.
            chosen = {name: new[name] for name in ("preferred_at",) if new.get(name)}
            old = {"archived_at": to_json(utc_now()), **dict.fromkeys(chosen)}
            new = {"archived_at": None, **chosen}

        model_id = after.model_of.get(key) or before.model_of.get(key)
        changes.append(RowChange(key, model_id, old, new))

    return sorted(changes, key=lambda one: (one.row.table, one.row.key))


# --- Keeping them -------------------------------------------------------------------------------


def keep(session: Session, event_id: UUID, changes: Iterable[RowChange]) -> None:
    session.add_all(
        UndoRow(
            event_id=event_id,
            model_id=one.model_id,
            position=position,
            table=one.row.table,
            key=list(one.row.key),
            before=one.before,
            after=one.after,
        )
        for position, one in enumerate(changes)
    )
    session.flush()


def kept(session: Session, event_id: UUID) -> list[RowChange]:
    rows = session.scalars(
        select(UndoRow).where(UndoRow.event_id == event_id).order_by(UndoRow.position)
    )

    return [
        RowChange(RowKey(row.table, tuple(row.key)), row.model_id, row.before, row.after)
        for row in rows
    ]


def set_quietly(session: Session, model_id: UUID, **values: object) -> None:
    """Changes a marker without making an open edit form of the model stale."""
    session.execute(
        update(Model).where(Model.id == model_id).values(updated_at=Model.updated_at, **values)
    )
    session.expire(session.get_one(Model, model_id))


# --- Putting them back --------------------------------------------------------------------------


def lock_named(session: Session, changes: Iterable[RowChange]) -> None:
    """Locks the collections, tags and saved searches in it, in the order that a merge uses.

    The caller locked the models first.
    """
    keys = [one.row for one in changes]

    for table in _LOCKED_BY_THEMSELVES:
        ids = [UUID(row.key[0]) for row in keys if row.table == table]

        if not ids:
            continue

        own_id = TABLES[table].row.__table__.c.id
        session.execute(
            select(own_id).where(own_id.in_(ids)).order_by(own_id).with_for_update()
        ).all()


def models_to_archive(changes: Iterable[RowChange]) -> list[UUID]:
    """The models that putting these rows back would archive."""
    return [
        UUID(one.row.key[0])
        for one in changes
        if one.row.table == "model" and one.before and one.before.get("archived_at") is not None
    ]


def is_as_left(session: Session, change: RowChange) -> bool:
    """Whether the row still is what the change made of it."""
    row = _load(session, change.row)

    if row is None or change.after is None:
        return row is None and change.after is None

    return all(to_json(getattr(row, name)) == value for name, value in change.after.items())


def put_back(session: Session, changes: Sequence[RowChange]) -> None:
    """Gives every row its old values. The caller checked them and holds the locks."""
    order = list(TABLES)
    parents_first = sorted(changes, key=lambda one: order.index(one.row.table))

    for one in reversed(parents_first):
        if one.before is None:
            session.delete(_load(session, one.row))

    session.flush()
    _make_room(session, changes)

    for one in parents_first:
        if one.before is None:
            continue

        table = TABLES[one.row.table]
        columns = table.row.__table__.columns
        values = {name: _from_json(columns[name], value) for name, value in one.before.items()}
        if one.row.table == "model" and one.before.keys() == {"favourited_at"}:
            set_quietly(session, UUID(one.row.key[0]), **values)
            continue

        row = _load(session, one.row)

        if row is None:
            session.add(table.row(**values))
        else:
            for name, value in values.items():
                setattr(row, name, value)

        session.flush()


def _make_room(session: Session, changes: Sequence[RowChange]) -> None:
    """Frees values that are unique at every moment, before other rows get them back.

    Revisions may swap parts, names and the mark "in use", and parts their names. A merged or
    renamed tag has the key of the refused or suggested one that it replaced on the model.
    """
    for one in changes:
        if one.before is None or one.after is None:
            continue

        if one.row.table == "tag" and "key" in one.before:
            tag = session.get_one(Tag, UUID(one.row.key[0]))
            tag.key = f"undo {tag.id}"

        if one.row.table == "part" and "name" in one.before:
            part = session.get_one(Part, UUID(one.row.key[0]))
            part.name = f"undo {part.id}"

        # A model has one chosen picture.
        if one.row.table == "file" and "is_cover" in one.before:
            session.get_one(ModelFile, UUID(one.row.key[0])).is_cover = False

        if one.row.table != "revision":
            continue

        revision = session.get_one(Revision, UUID(one.row.key[0]))

        if "label" in one.before:
            revision.label = f"undo {revision.id}"

        if "preferred_at" in one.before:
            revision.preferred_at = None

    session.flush()


def _load(session: Session, key: RowKey) -> Any:
    table = TABLES[key.table]
    columns = table.row.__table__.columns
    values = tuple(
        _from_json(columns[name], value) for name, value in zip(table.key, key.key, strict=True)
    )

    return session.get(table.row, values, populate_existing=True)


# --- JSON ---------------------------------------------------------------------------------------


def to_json(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()

    if isinstance(value, UUID):
        return str(value)

    # Without trailing zeros, so that a stored size equals the one that was given.
    return format(value.normalize(), "f") if isinstance(value, Decimal) else value


def _from_json(column: KeyedColumnElement[Any], value: Any) -> Any:
    if value is None:
        return None

    match column.type:
        case Uuid():
            return UUID(value)
        case UtcDateTime() | DateTime():
            return datetime.fromisoformat(value)
        case Date():
            return date.fromisoformat(value)
        case Numeric():
            return Decimal(value)
        case _:
            return value


def row_to_json(row: Base) -> Values:
    """All columns of a row, for a row that is put back later."""
    return {one.name: to_json(getattr(row, one.name)) for one in row.__table__.columns}


def row_from_json[Row: Base](kind: type[Row], values: Values) -> Row:
    columns = kind.__table__.columns

    return kind(**{name: _from_json(columns[name], value) for name, value in values.items()})


def model_ids_of(changes: Iterable[RowChange]) -> SomeOf[UUID]:
    return {one.model_id for one in changes if one.model_id is not None}
