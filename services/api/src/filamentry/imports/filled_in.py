"""What the app fills in for a file while the owner hasn't touched it: name, source and tags."""

import re
from typing import Any
from urllib.parse import urlsplit

from filamentry.core.colours import colour_name
from filamentry.core.text import visible_text
from filamentry.imports import gcode_names
from filamentry.imports.models import ImportRecord
from filamentry.imports.parsing.types import ParsedFile
from filamentry.imports.schemas_adding import FilledInOut, ImportDraft

DEFAULT_COLLECTION = "Incoming"
MAX_DESCRIPTION = 500
_NUMBERS = ("two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
_ADDRESS = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


def fill_in(record: ImportRecord, parsed: ParsedFile | None, draft: ImportDraft) -> FilledInOut:
    data = parsed.metadata if parsed else {}
    description = _plain(data.get("description"))

    return FilledInOut(
        name=gcode_names.guessed_name(record.file_name, parsed),
        collection=DEFAULT_COLLECTION,
        creator=_short(data.get("designer")),
        licence=_short(data.get("licence")),
        source_url=_address_in(data.get("description")),
        description=description[:MAX_DESCRIPTION] if description else None,
        suggested_tags=[
            tag
            for tag in suggested_tags(parsed)
            if tag.casefold() not in {one.casefold() for one in draft.tags}
        ],
    )


def value_of(draft: ImportDraft, filled: FilledInOut, field: str) -> str | None:
    """What the owner made of the field, else what the app filled in. Emptied stays empty."""
    value: Any = getattr(draft if field in draft.model_fields_set else filled, field)

    return visible_text(value)


def _short(value: str | None) -> str | None:
    text = visible_text(value)

    return text[:120] if text else None


def _plain(value: str | None) -> str | None:
    """Tags of a website's description are taken out; the rest is plain text, never formatting."""
    if not value:
        return None

    return visible_text(" ".join(re.sub(r"<[^<>]*>", " ", value).split()))


def _address_in(value: str | None) -> str | None:
    """Only a web address, and only when the text holds one of them."""
    found = {one.rstrip(".,;)") for one in _ADDRESS.findall(value or "")}

    if len(found) != 1:
        return None

    [address] = found

    try:
        parts = urlsplit(address)
    except ValueError:
        return None

    return address if parts.hostname and "@" not in parts.netloc and len(address) <= 2000 else None


def suggested_tags(parsed: ParsedFile | None) -> list[str]:
    """From fixed rules, also with AI off: material, plates, colours and the longest side."""
    if parsed is None:
        return []

    channels = [one for plate in parsed.plates for one in plate.channels if one.grams != 0]
    tags = list(dict.fromkeys(one.material for one in channels if visible_text(one.material)))
    colours = {name for one in channels if (name := colour_name(None, one.colour_hex))}

    if len(parsed.plates) > 1:
        tags.append(f"{_in_words(len(parsed.plates))} plates")

    if len(colours) > 1:
        tags.append(f"{_in_words(len(colours))} colours")

    sizes = [
        side
        for one in parsed.objects
        for side in (one.size_x, one.size_y, one.size_z)
        if side is not None
    ]
    unit = parsed.geometry.unit if parsed.geometry else None

    # An STL names no unit and is read as millimetres.
    if sizes and unit in (None, "mm") and round(max(sizes)) > 0:
        tags.append(f"{round(max(sizes))} mm")

    return [tag[:40] for tag in tags if tag]


def _in_words(number: int) -> str:
    return _NUMBERS[number - 2] if number <= 10 else str(number)
