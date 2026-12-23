"""How the history writes grams, prices and names. The sentences are in ``history_text``."""

from collections.abc import Iterable, Mapping
from datetime import datetime
from decimal import Decimal
from string.templatelib import Template
from uuid import UUID

from filamentry.activity.contracts import Actor, ActorType, LinkedItem, Wording
from filamentry.activity.sentences import moment, shortened
from filamentry.core.clock import local_timezone, utc_now
from filamentry.spools.contracts import SlotKind
from filamentry.spools.models import Spool

_WHO = {
    ActorType.OWNER: "You",
    ActorType.APP: "Filamentry",
    ActorType.CONNECTOR: "The printer",
    ActorType.AI: "AI",
}

_NUMBER_WORDS = (
    *("no", "one", "two", "three", "four", "five", "six"),
    *("seven", "eight", "nine", "ten", "eleven", "twelve"),
)


def who(actor: Actor) -> str:
    """In the history of one item a sentence starts with who: "You weighed it"."""
    return _WHO[actor.type]


def spool_item(
    spool: Spool, sentence: Wording | None = None, detail: Wording | None = None
) -> LinkedItem:
    """The spool as it is called now, always with its code."""
    return LinkedItem("spool", spool.id, spool.label, spool.code, sentence=sentence, detail=detail)


# --- Grams and prices -----------------------------------------------------------------------------


def amount(grams: Decimal) -> str:
    """The stored value: ``12.7 g``, ``1,209 g``, ``−2 g``. Never rounded."""
    text = f"{abs(grams):,f}"
    text = text.rstrip("0").rstrip(".") if "." in text else text

    return f"{'−' if grams < 0 else ''}{text} g"


def known_amount(grams: Decimal | None) -> str:
    return "unknown" if grams is None else amount(grams)


def left(grams: Decimal | None) -> str:
    return "Unknown how much is left." if grams is None else f"{amount(grams)} left."


def price(euros: Decimal) -> str:
    return f"€ {euros:,.2f}"


def balances(
    spools: Mapping[UUID, Spool],
    before: Mapping[UUID, Decimal | None],
    after: Mapping[UUID, Decimal | None],
) -> list[Template]:
    """What is left on each spool, old to new, as sentences of their own."""
    return [
        t"{spool_item(spool)}: {_balance(before[spool.id], after[spool.id])}"
        for spool in in_code_order(spools)
    ]


def _balance(before: Decimal | None, after: Decimal | None) -> str:
    if before == after:
        return "still unknown how much is left." if after is None else f"still {left(after)}"

    return f"{known_amount(before)} to {known_amount(after)} left."


# --- Words ----------------------------------------------------------------------------------------


def in_code_order(spools: Mapping[UUID, Spool]) -> list[Spool]:
    return sorted(spools.values(), key=lambda spool: spool.code)


def sentence_case(text: str) -> str:
    return text[:1].upper() + text[1:]


def number_word(number: int) -> str:
    return _NUMBER_WORDS[number] if number < len(_NUMBER_WORDS) else f"{number:,}"


def quoted(note: str) -> str:
    """A note of the owner, cut off when it is long."""
    return f'"{shortened(" ".join(note.split()))}"'


def joined(pieces: Iterable[Wording | None]) -> Template | None:
    """Sentences after each other. None: there is nothing to say."""
    whole: Template | None = None

    for piece in pieces:
        if piece:
            whole = t"{piece}" if whole is None else whole + t" {piece}"

    return whole


def when_earlier(words: str, at: datetime) -> str | None:
    """``Weighed on 13 January, 20:14.``, or None when that is the moment of the entry itself."""
    stated = moment(at)

    return None if stated == moment(utc_now()) else f"{words} {stated}."


def weighing_time(at: datetime) -> str:
    """After "the weighing": ``at 20:05`` today, ``of 13 January, 20:05`` on another local day."""
    zone = local_timezone()
    local = at.astimezone(zone)

    if local.date() == utc_now().astimezone(zone).date():
        return f"at {local:%H:%M}"

    return f"of {moment(at)}"


# --- Slots ----------------------------------------------------------------------------------------


def slot_name(kind: SlotKind, channel: int | None) -> str:
    names = {
        SlotKind.FEEDER: f"slot {channel}",
        SlotKind.EXTERNAL: "the spool holder",
        SlotKind.UNKNOWN: "an unknown slot",
    }

    return names[kind]


def slot_title(kind: SlotKind, channel: int | None) -> str:
    """At the start of a line: ``Slot 2``, ``Spool holder``."""
    return sentence_case(slot_name(kind, channel).removeprefix("the ").removeprefix("an "))


def into_slot(kind: SlotKind, channel: int | None) -> str:
    return f"{'on' if kind is SlotKind.EXTERNAL else 'in'} {slot_name(kind, channel)}"


def out_of_slot(kind: SlotKind, channel: int | None) -> str:
    return f"{'off' if kind is SlotKind.EXTERNAL else 'out of'} {slot_name(kind, channel)}"
