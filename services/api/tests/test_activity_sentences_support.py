"""How a module's tests check what the history says. Holds no tests itself.

    entry = the_entry(session, "spool.weighed")
    check_entry(
        entry,
        reads="Weighed [White W-02]",
        under="786 g on the scale, 566 g left.",
        linked={spool_id, attempt_id},
    )

The typed parts are written out so that a link and a bold name can be told from text:
``[link]``, ``**bold name**``, ``?suggested tag?`` and ``#accepted tag#``.
"""

from collections.abc import Collection, Mapping, Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service
from filamentry.activity.contracts import (
    AcceptedTagPart,
    ActivityEntry,
    ActivityFilter,
    LinkPart,
    NamePart,
    SentencePart,
    SuggestedTagPart,
)


def written_out(parts: Sequence[SentencePart]) -> str:
    return "".join(_written_out(part) for part in parts)


def _written_out(part: SentencePart) -> str:
    match part:
        case LinkPart():
            return f"[{part.plain}]"
        case NamePart():
            return f"**{part.plain}**"
        case SuggestedTagPart():
            return f"?{part.plain}?"
        case AcceptedTagPart():
            return f"#{part.plain}#"
        case _:
            return part.plain


def the_entry(session: Session, action: str) -> ActivityEntry:
    """The only entry of this kind; a second one is a mistake too."""
    entries, _ = service.list_events(session, ActivityFilter(actions=(action,)), limit=10)
    assert len(entries) == 1, f"{len(entries)} entries of {action}"

    return entries[0]


def check_entry(
    entry: ActivityEntry,
    *,
    reads: str,
    under: str = "",
    linked: Collection[UUID] = (),
    own: Mapping[UUID, tuple[str, str]] | None = None,
) -> None:
    """The sentence, the line under it and everything the entry must be found under.

    ``own`` holds the sentence and the line that an item shows in its own history. An item that
    has them without being named here fails.
    """
    assert written_out(entry.sentence) == reads
    assert written_out(entry.detail) == under

    items = {item.id: item for item in entry.items}
    assert set(linked) <= set(items)

    spools_without_code = [item for item in entry.items if item.kind == "spool" and not item.code]
    assert spools_without_code == []

    own_texts = {
        item.id: (written_out(item.sentence), written_out(item.detail))
        for item in entry.items
        if item.sentence or item.detail
    }
    assert own_texts == dict(own or {})
