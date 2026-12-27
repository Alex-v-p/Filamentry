"""How the printer's history writes grams and times. The sentences are in ``history_text``."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from string.templatelib import Template

from filamentry.activity.contracts import Actor, ActorType, LinkedItem, Sentence, TextPart, Wording
from filamentry.activity.sentences import SENTENCE_LIMIT, moment, shortened, write
from filamentry.core.clock import local_timezone

_WHO = {
    ActorType.OWNER: "You",
    ActorType.APP: "Filamentry",
    ActorType.CONNECTOR: "The printer",
    ActorType.AI: "AI",
}


@dataclass(frozen=True)
class UsedLine:
    """A confirmed line, for a sentence. ``grams`` None: unknown, with ``at_least_g`` the part that
    is known. Without a spool: an unknown one."""

    grams: Decimal | None
    spool: LinkedItem | None
    at_least_g: Decimal | None = None


def who(actor: Actor) -> str:
    """In the history of one item a sentence starts with who: "You saved the result"."""
    return _WHO[actor.type]


def said_by(actor: Actor, sentence: Wording) -> Sentence:
    """``Saved the result of Comb`` as ``You saved the result of Comb``.

    For everything else the entry belongs to, such as the spools. The sentence starts with a verb.
    """
    first, *others = write(sentence, SENTENCE_LIMIT).parts
    assert isinstance(first, TextPart)  # noqa: S101 - it starts with its verb

    return Sentence(
        (TextPart(f"{who(actor)} {first.text[:1].lower()}{first.text[1:]}"), *others),
    )


def joined(pieces: Iterable[Wording | None]) -> Template | None:
    """Sentences after each other. None: there is nothing to say."""
    whole: Template | None = None

    for piece in pieces:
        if piece:
            whole = t"{piece}" if whole is None else whole + t" {piece}"

    return whole


def quoted(note: str | None) -> str:
    """A note of the owner, cut off when it is long."""
    return "none" if note is None else f'"{shortened(" ".join(note.split()))}"'


def duration_change(before: int | None, after: int | None) -> str:
    """``1 h to 1 h 30 min``, with the seconds only where they make the difference."""
    old, new = _duration(before), _duration(after)

    if old == new:
        old, new = _duration(before, with_seconds=True), _duration(after, with_seconds=True)

    return f"{old} to {new}"


def _duration(seconds: int | None, *, with_seconds: bool = False) -> str:
    """``1 h 5 min``, ``40 min``, ``30 s``."""
    if seconds is None:
        return "unknown"

    if seconds < 60:
        return f"{seconds} s"

    hours, minutes = divmod(seconds // 60, 60)
    rest = seconds % 60 if with_seconds else 0
    pieces = [
        f"{hours:,} h" if hours else "",
        f"{minutes} min" if minutes else "",
        f"{rest} s" if rest else "",
    ]

    return " ".join(piece for piece in pieces if piece)


def clock(at: datetime, entry_at: datetime) -> str:
    """``18:36``, with the day when that is another one than the day of the entry."""
    zone = local_timezone()
    local = at.astimezone(zone)

    if local.date() == entry_at.astimezone(zone).date():
        return f"{local:%H:%M}"

    return moment(at)
