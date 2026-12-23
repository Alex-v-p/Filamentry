"""Names and other short texts that somebody types: a name has to show something."""

import unicodedata
from typing import Annotated

from pydantic import AfterValidator

# Drawn as nothing or as an empty space, although Unicode counts them as letters or symbols: the
# Hangul fillers and the empty Braille pattern.
_EMPTY_LETTERS = frozenset("\u115f\u1160\u3164\uffa0\u2800")

# Major Unicode categories that show nothing by themselves: control and formatting characters
# (a zero-width space), separators (a space) and marks that only change the letter before them.
_NOTHING_BY_ITSELF = frozenset("CZM")


def _is_visible(character: str) -> bool:
    return (
        unicodedata.category(character)[0] not in _NOTHING_BY_ITSELF
        and character not in _EMPTY_LETTERS
    )


def visible_text(value: str | None) -> str | None:
    """The text without the spaces around it; None when there is nothing in it to see."""
    if value is None or not any(map(_is_visible, value)):
        return None

    return value.strip()


def _require_visible(value: str) -> str:
    text = visible_text(value)

    if text is None:
        raise ValueError("Enter a name with at least one visible character.")

    return text


# For the fields of a request. Add the length that fits: ``Annotated[VisibleName, Field(...)]``.
VisibleName = Annotated[str, AfterValidator(_require_visible)]
