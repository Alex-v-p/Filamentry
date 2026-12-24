"""Names and other short texts that somebody types: a name has to show something."""

import unicodedata
from typing import Annotated

from pydantic import AfterValidator

# Drawn as nothing or as an empty space, although Unicode counts them as letters or symbols: the
# Hangul fillers and the empty Braille pattern.
_EMPTY_LETTERS = frozenset("\u115f\u1160\u3164\uffa0\u2800")

# Unicode categories that show nothing by themselves: control and formatting characters (a
# zero-width space), halves of a character pair, separators (a space) and marks that only change
# the letter before them. Unassigned (Cn) and private-use (Co) characters are not among them: an
# emoji newer than Python's Unicode tables counts as unassigned, although a current phone draws it.
_NOTHING_BY_ITSELF = ("Cc", "Cf", "Cs", "Z", "M")


def _is_visible(character: str) -> bool:
    return (
        not unicodedata.category(character).startswith(_NOTHING_BY_ITSELF)
        and character not in _EMPTY_LETTERS
    )


def visible_text(value: str | None) -> str | None:
    """The text without the spaces around it; None when there is nothing in it to see."""
    if value is None or not any(map(_is_visible, value)):
        return None

    return value.strip()


def _require_storable(value: str) -> str:
    """PostgreSQL cannot store the NUL character or half of a character pair."""
    if "\x00" in value:
        raise ValueError("Remove the invisible NUL character from this text.")

    # For example an emoji that was cut in two.
    if any(unicodedata.category(character) == "Cs" for character in value):
        raise ValueError("Remove the incomplete character from this text.")

    return value


def _require_visible(value: str) -> str:
    text = visible_text(value)

    if text is None:
        raise ValueError("Enter a name with at least one visible character.")

    return text


# For the fields of a request. Add the length that fits: ``Annotated[VisibleName, Field(...)]``.
# ``StorableText`` is for a text that may be empty, ``VisibleName`` for one that has to show.
StorableText = Annotated[str, AfterValidator(_require_storable)]
VisibleName = Annotated[StorableText, AfterValidator(_require_visible)]
