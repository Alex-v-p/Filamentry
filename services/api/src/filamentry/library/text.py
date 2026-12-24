"""Folding of names, tags and search words, and the check of saved web addresses."""

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit

from filamentry.core.errors import InvalidInputError
from filamentry.core.text import visible_text

# "25mm" and "25 mm" are the same thing.
_UNITS = "mm|cm|kg|g|m"
_NUMBER_AND_UNIT = re.compile(rf"(\d)\s*({_UNITS})\b")
_UNIT_BEHIND_NUMBER = re.compile(rf"(?<=\d)(?:{_UNITS})$", re.IGNORECASE)
# Letters and digits, each with the accents that are written behind it.
_WORD = re.compile(r"(?:[^\W_][\u0300-\u036f]*)+")

# The words that a search leaves out (D1, "What counts as a word").
STOP_WORDS = frozenset(
    """
    a an and or the for of in on to with through that this it go goes thing something
    de het een en of voor van in op met door die dat iets ding
    """.split()  # noqa: SIM905 - one readable block of words
)


@dataclass(frozen=True)
class WordAt:
    """A folded word and where it stands in the text as it was written."""

    word: str
    start: int
    end: int


def fold(value: str) -> str:
    """Lower case, no accents, single spaces, and a space between a number and its unit."""
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(character for character in decomposed if not unicodedata.combining(character))

    return " ".join(_NUMBER_AND_UNIT.sub(r"\1 \2", plain).split())


def words_at(value: str) -> list[WordAt]:
    found = []

    for match in _WORD.finditer(value):
        start, end = match.span()
        unit = _UNIT_BEHIND_NUMBER.search(match.group())
        middle = start + unit.start() if unit else end

        for part_start, part_end in ((start, middle), (middle, end)):
            if part_start < part_end:
                # A character such as ½ folds to more than one word; they share its place.
                found += [
                    WordAt(word, part_start, part_end)
                    for word in _WORD.findall(fold(value[part_start:part_end]))
                ]

    return found


def words(value: str) -> list[str]:
    return [found.word for found in words_at(value)]


def search_terms(query: str) -> list[str]:
    """The words of a query that are worth looking for, each once.

    When only words such as "the" were typed, those are looked for.
    """
    typed = list(dict.fromkeys(words(query)))

    return [word for word in typed if word not in STOP_WORDS] or typed


def clean_label(value: str, what: str) -> str:
    """A name or tag on one line, as typed. It has to show something."""
    label = " ".join(value.split())

    if visible_text(label) is None:
        raise InvalidInputError(f"{what} cannot be empty.")

    return label


def text_or_none(value: str | None) -> str | None:
    """A text field as typed. An emptied one has no value; only blanks is empty too."""
    return value if value and value.strip() else None


def check_url(url: str) -> str:
    """The address as typed, after checking that it is a plain web link."""
    url = url.strip()
    has_bad_character = any(character.isspace() or not character.isprintable() for character in url)

    try:
        parts = urlsplit(url)
        _ = parts.port  # reading it validates it
    except ValueError:
        parts = None

    if (
        has_bad_character
        or parts is None
        or parts.scheme.lower() not in ("http", "https")
        or not parts.hostname
        or "@" in parts.netloc
    ):
        raise InvalidInputError(
            "A source link must be a web address that starts with http:// or https://, "
            "without a user name or spaces."
        )

    return url


def url_key(url: str) -> str:
    """The same page written differently gives the same key.

    A digest, because an address can be longer than an index entry may be.
    """
    parts = urlsplit(check_url(url))
    host = (parts.hostname or "").removeprefix("www.")
    port = "" if parts.port in (None, 80, 443) else f":{parts.port}"
    query = urlencode(
        sorted(
            (name, value)
            for name, value in parse_qsl(parts.query, keep_blank_values=True)
            if not name.lower().startswith("utm_")
        )
    )

    normalised = f"{host}{port}{parts.path.rstrip('/')}" + (f"?{query}" if query else "")

    # Sites that route with "#" have one page per fragment; other fragments point within a page.
    if parts.fragment.startswith(("/", "!")):
        normalised += f"#{parts.fragment}"

    return hashlib.sha256(normalised.encode()).hexdigest()
