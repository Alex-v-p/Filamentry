"""What an entry looks like in its row: the text as typed parts, and the items."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Annotated, Any
from uuid import UUID

from pydantic import Field, TypeAdapter

from filamentry.activity.contracts import (
    ActivityEvent,
    EntryItem,
    LinkedItem,
    SentencePart,
    Wording,
)
from filamentry.activity.sentences import (
    DETAIL_LIMIT,
    SENTENCE_LIMIT,
    Written,
    require_spool_code,
    write,
)

type StoredParts = list[dict[str, Any]]

_PARTS: TypeAdapter[tuple[SentencePart, ...]] = TypeAdapter(
    tuple[Annotated[SentencePart, Field(discriminator="type")], ...]
)


@dataclass(frozen=True)
class EntryText:
    """The columns that hold the words of an entry."""

    sentence: StoredParts
    detail: StoredParts
    summary: str
    items: list[dict[str, Any]]


def text_of(event: ActivityEvent, inherited: Sequence[LinkedItem] = ()) -> EntryText:
    """``inherited`` are the items of the entry that this one undoes."""
    wording = event.sentence if event.sentence is not None else event.summary
    assert wording is not None  # noqa: S101 - an event has one of the two
    sentence = write(wording, SENTENCE_LIMIT)
    detail = _write_detail(event.detail)

    return EntryText(
        sentence=_stored_parts(sentence),
        detail=_stored_parts(detail),
        summary="\n".join(text.plain for text in (sentence, detail) if text.parts),
        items=[
            _stored_item(item)
            for item in _all_items(event, [*sentence.items, *detail.items, *inherited])
        ],
    )


def _write_detail(wording: Wording | None) -> Written:
    return Written() if wording is None else write(wording, DETAIL_LIMIT)


def _stored_parts(written: Written) -> StoredParts:
    stored: StoredParts = _PARTS.dump_python(tuple(written.parts), mode="json")

    return stored


def _all_items(event: ActivityEvent, others: Sequence[LinkedItem]) -> list[LinkedItem]:
    """The items the module gave, then the others, each ID once."""
    for item in event.items:
        require_spool_code(item)

    found: dict[UUID, LinkedItem] = {}
    waiting = [*event.items, *others]

    while waiting:
        item = waiting.pop(0)

        known = found.get(item.id)
        found[item.id] = item if known is None else _combined(known, item)

        # The item's own sentence can name others: "For six plates of NAS enclosure".
        for wording in (item.sentence, item.detail):
            if wording is not None:
                waiting += write(wording, DETAIL_LIMIT).items

    items = list(found.values())

    if event.target_id is not None and event.target_id not in found:
        target = LinkedItem(event.target_type, event.target_id, event.target_label)

        if event.sentence is not None:
            require_spool_code(target)

        items.insert(0, target)

    return items


def _combined(first: LinkedItem, later: LinkedItem) -> LinkedItem:
    """The same item given twice, for example as a bare link and with its own sentence.

    An entry is never rewritten, so nothing may be dropped here without a word.
    """
    if first.facts and later.facts and first.facts != later.facts:
        raise ValueError(f"A {first.kind} is given twice with different facts.")

    return replace(
        first,
        facts=first.facts or later.facts,
        sentence=_own_text(first.kind, first.sentence, later.sentence),
        detail=_own_text(first.kind, first.detail, later.detail),
    )


def _own_text(kind: str, first: Wording | None, later: Wording | None) -> Wording | None:
    if first is None or later is None:
        return later if first is None else first

    # Two templates are never equal, so their parts are compared.
    if write(first, DETAIL_LIMIT).parts != write(later, DETAIL_LIMIT).parts:
        raise ValueError(f"A {kind} is given twice with different texts of its own.")

    return first


def _stored_item(item: LinkedItem) -> dict[str, Any]:
    sentence = Written() if item.sentence is None else write(item.sentence, SENTENCE_LIMIT)

    return {
        "kind": item.kind,
        "id": str(item.id),
        "name": item.name,
        "code": item.code,
        "facts": item.facts,
        "sentence": _stored_parts(sentence),
        "detail": _stored_parts(_write_detail(item.detail)),
    }


def read_parts(stored: StoredParts) -> tuple[SentencePart, ...]:
    return _PARTS.validate_python(stored)


def read_items(stored: Sequence[dict[str, Any]]) -> tuple[EntryItem, ...]:
    return tuple(
        EntryItem(
            kind=item["kind"],
            id=UUID(item["id"]),
            name=item["name"],
            code=item["code"],
            facts=item["facts"],
            sentence=read_parts(item["sentence"]),
            detail=read_parts(item["detail"]),
        )
        for item in stored
    )


def linked_again(stored: Sequence[dict[str, Any]]) -> list[LinkedItem]:
    """The items of an entry for the one that undoes it, which has its own words."""
    return [LinkedItem(item.kind, item.id, item.name, item.code) for item in read_items(stored)]
