"""Finding the things that the history mentions, for the menu under the search field."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import column, func, literal, or_, select
from sqlalchemy.dialects.postgresql import JSONB, distinct_on
from sqlalchemy.orm import Session

from filamentry.activity.contracts_list import KnownItem
from filamentry.activity.models import ActivityRecord
from filamentry.core.undo import UndoRegistry


@dataclass(frozen=True)
class _NamedItem:
    kind: str
    id: UUID
    name: str
    code: str | None


def _items_called(session: Session, words: str, *, limit: int) -> list[_NamedItem]:
    """The linked items that ever had this in their name or code, by their newest name.

    The one that the history mentioned last comes first.
    """
    items = func.jsonb_array_elements(ActivityRecord.items).table_valued(
        column("value", JSONB), name="items"
    )
    item = items.c.value
    item_id = item["id"].astext
    name = item["name"].astext
    code = item["code"].astext
    named = (
        select(
            item["kind"].astext.label("kind"),
            item_id.label("id"),
            name.label("name"),
            code.label("code"),
            ActivityRecord.occurred_at,
            ActivityRecord.recorded_at,
        )
        .select_from(ActivityRecord)
        .join(items, literal(value=True))
        .where(name.is_not(None))
        .subquery()
    )
    found = (
        select(named.c.id, func.max(named.c.occurred_at).label("last_at"))
        .group_by(named.c.id)
        .having(
            func.bool_or(
                or_(
                    named.c.name.icontains(words, autoescape=True),
                    func.coalesce(named.c.code, "").icontains(words, autoescape=True),
                )
            )
        )
        .order_by(func.max(named.c.occurred_at).desc(), named.c.id)
        .limit(limit)
        .subquery()
    )
    newest = (
        select(named.c.kind, named.c.id, named.c.name, named.c.code, found.c.last_at)
        .join(found, found.c.id == named.c.id)
        .ext(distinct_on(named.c.id))
        .order_by(named.c.id, named.c.recorded_at.desc())
        .subquery()
    )

    return [
        _NamedItem(kind, UUID(own_id), newest_name, newest_code)
        for kind, own_id, newest_name, newest_code in session.execute(
            select(newest.c.kind, newest.c.id, newest.c.name, newest.c.code).order_by(
                newest.c.last_at.desc(), newest.c.id
            )
        )
    ]


def items_like(
    session: Session, registry: UndoRegistry, words: str, *, limit: int
) -> list[KnownItem]:
    found = _items_called(session, words, limit=limit)
    items = []

    for one in found:
        kind = registry.items_of(one.kind)
        known = None if kind is None else kind.find(session, [one.id])

        items.append(
            KnownItem(
                kind=one.kind,
                id=one.id,
                name=one.name,
                code=one.code,
                is_gone=known is not None and one.id not in known,
                is_demo=None if known is None else known.get(one.id),
            )
        )

    return items
