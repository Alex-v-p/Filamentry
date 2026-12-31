"""Writing the finished text of an entry, and small helpers for the modules that word it.

A module writes a template that reads like its row in docs/design/D9.md, "What is written down":

    model = LinkedItem("model", model_id, "Cable comb")
    tags = [AcceptedTagPart("cable"), AcceptedTagPart("desk")]

    ActivityEvent(..., sentence=t"Added the tags {tags} to {model}")

Only the template is wording. What goes between the braces is data and is never read as a template
or as markup.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time
from decimal import Decimal
from string.templatelib import Interpolation, Template, convert
from typing import Any

from filamentry.activity.contracts import (
    AcceptedTagPart,
    LinkedItem,
    LinkPart,
    NamePart,
    Sentence,
    SentencePart,
    SuggestedTagPart,
    TextPart,
    Wording,
)
from filamentry.core.clock import local_timezone, utc_now

# Longer text is cut off, never refused: history must not stop the owner's change. The items of an
# entry are kept in full, so it is still found under everything it belongs to.
NAME_LIMIT = 300
SENTENCE_LIMIT = 1000
DETAIL_LIMIT = 2000
CUT_OFF = "…"

SPOOL = "spool"

# What a template may format itself, as in ``{count:,}``.
_FORMATTED = (str, int, float, Decimal, date, time)


# --- Helpers for wording ------------------------------------------------------------------------


def counted(number: int, one: str, many: str | None = None) -> str:
    """``1 picture``, ``2 pictures``, ``1,200 pictures``."""
    return f"{number:,} {one if number == 1 else many or f'{one}s'}"


def amount(grams: Decimal) -> str:
    """``12.7 g``, ``1,209 g``, ``−2 g``: the stored value, never rounded."""
    text = f"{abs(grams):,f}"
    text = text.rstrip("0").rstrip(".") if "." in text else text

    return f"{'−' if grams < 0 else ''}{text} g"


def old_to_new(old: Wording | LinkedItem | None, new: Wording | LinkedItem | None) -> Template:
    """``22 g to 24 g``. A value nobody knows reads "Unknown", never 0."""
    before = "Unknown" if old is None else old
    after = "unknown" if new is None else new

    return t"{before} to {after}"


def shortened(text: str, limit: int = 80) -> str:
    """The start of a long note."""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + CUT_OFF


def calendar_date(instant: datetime) -> str:
    """A fixed date for saved history, with the weekday this year and the year otherwise."""
    zone = local_timezone()
    local = instant.astimezone(zone)

    if local.year == utc_now().astimezone(zone).year:
        return f"{local:%a} {local.day} {local:%b}"

    return f"{local.day} {local:%b} {local.year}"


def moment(instant: datetime) -> str:
    local = instant.astimezone(local_timezone())

    return f"{calendar_date(instant)}, {local:%H:%M}"


def change(old: Any, new: Any, unit: str | None = None) -> dict[str, Any]:
    """One value of ``ActivityEvent.changes``. JSON values only: grams as strings."""
    values = {"from": old, "to": new}

    return values if unit is None else {**values, "unit": unit}


# --- From a wording to parts --------------------------------------------------------------------


@dataclass
class Written:
    """The parts of one text, and the items it links to."""

    parts: list[SentencePart] = field(default_factory=list)
    items: list[LinkedItem] = field(default_factory=list)

    @property
    def plain(self) -> str:
        return "".join(part.plain for part in self.parts)


def write(wording: Wording, limit: int) -> Written:
    written = Written()
    _add(written, wording)

    if not written.plain.strip():
        raise ValueError("The text of a history entry is empty.")

    written.parts = _cut_off(written.parts, limit)

    return written


def _add(written: Written, piece: object) -> None:
    match piece:
        case Template():
            for bit in piece:
                _add(written, _value(bit) if isinstance(bit, Interpolation) else bit)
        case Sentence():
            for part in piece.parts:
                _add(written, part)
        case LinkedItem():
            written.items.append(piece)
            written.parts.append(_link_to(piece))
        case LinkPart():
            _add(written, LinkedItem(piece.kind, piece.id, piece.name, piece.code))
        case TextPart():
            _add_text(written, piece.text)
        case NamePart() | SuggestedTagPart() | AcceptedTagPart():
            written.parts.append(replace(piece, text=_name(piece.text)))
        case str():
            _add_text(written, piece)
        case int() if not isinstance(piece, bool):
            _add_text(written, str(piece))
        case list() | tuple():
            _add_list(written, piece)
        case _:
            # None as well: what is unknown is said in words. Grams get their unit first.
            raise TypeError(f"{type(piece).__name__} can't be part of a history sentence.")


def _value(interpolation: Interpolation[Any]) -> object:
    """The value itself, unless the template formats it: ``{count:,}``."""
    value = interpolation.value

    if interpolation.conversion is None and not interpolation.format_spec:
        return value

    # Anything else would be stored as Python writes it: "None", "Template(strings=...)".
    if not isinstance(value, _FORMATTED) or isinstance(value, bool):
        raise TypeError(f"{type(value).__name__} can't be formatted in a history sentence.")

    return format(convert(value, interpolation.conversion), interpolation.format_spec)


def _add_text(written: Written, text: str) -> None:
    last = written.parts[-1] if written.parts else None

    if isinstance(last, TextPart):
        written.parts[-1] = TextPart(last.text + text)
    elif text:
        written.parts.append(TextPart(text))


def _add_list(written: Written, pieces: Sequence[object]) -> None:
    """``A, B and C``. Tags are shown as labels, so between those a space is enough."""
    if not pieces:
        raise ValueError("A list in a history sentence is empty.")

    are_tags = all(isinstance(piece, SuggestedTagPart | AcceptedTagPart) for piece in pieces)

    for position, piece in enumerate(pieces):
        if position > 0 and are_tags:
            _add_text(written, " ")
        elif position > 0:
            _add_text(written, " and " if position == len(pieces) - 1 else ", ")

        _add(written, piece)


def _link_to(item: LinkedItem) -> LinkPart:
    if item.name is None:
        raise ValueError(f"A link to a {item.kind} needs the name it has now.")

    require_spool_code(item)

    return LinkPart(item.kind, item.id, _name(item.name), item.code)


def require_spool_code(item: LinkedItem) -> None:
    """Two spools can have the same name, so the code always stands beside it."""
    if item.kind == SPOOL and not item.code:
        raise ValueError("A spool in the history needs its code.")


def _name(name: str) -> str:
    if not name.strip():
        raise ValueError("A name in a history sentence is empty.")

    return shortened(name, NAME_LIMIT)


def _cut_off(parts: Sequence[SentencePart], limit: int) -> list[SentencePart]:
    """Only text is cut in the middle; a name that doesn't fit is left out as a whole."""
    if sum(len(part.plain) for part in parts) <= limit:
        return list(parts)

    kept: list[SentencePart] = []
    room = limit - len(CUT_OFF)

    for part in parts:
        if len(part.plain) > room:
            rest = part.text[:room] if isinstance(part, TextPart) else ""
            return [*kept, TextPart(rest + CUT_OFF)]

        kept.append(part)
        room -= len(part.plain)

    return kept
