"""Folding of names, tags and search words, and the check of saved web addresses."""

import hashlib
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit

from filamentry.core.errors import InvalidInputError

# "25mm" and "25 mm" are the same thing.
_NUMBER_AND_UNIT = re.compile(r"(\d)\s*(mm|cm|kg|g|m)\b")
_WORD = re.compile(r"[^\W_]+")

# English and Dutch words that say nothing about which model is meant.
STOP_WORDS = frozenset(
    """
    a an and are around as at be been but by can did do find for from get go goes going had has
    have how i in into is it its me my of on one or our show that the their them then there these
    thing things this those through to us use used was we were what when where which who will
    with you your mm cm
    aan al als bij dan dat de deze die dit door een en er het hier hoe ik in is je met mijn naar
    niet nog of om onder ook op over te tot uit van voor wat we welke wie zijn zo ding
    """.split()  # noqa: SIM905 - one readable block of words
)


def fold(value: str) -> str:
    """Lower case, no accents, single spaces, and a space between a number and its unit."""
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(character for character in decomposed if not unicodedata.combining(character))

    return " ".join(_NUMBER_AND_UNIT.sub(r"\1 \2", plain).split())


def words(value: str) -> list[str]:
    return _WORD.findall(fold(value))


def search_terms(query: str) -> list[str]:
    """The words of a query that are worth looking for, each once."""
    meaningful = [word for word in words(query) if word not in STOP_WORDS]
    # Single letters only count when there is nothing else to go on.
    longer = [word for word in meaningful if len(word) > 1 or word.isdigit()]

    return list(dict.fromkeys(longer or meaningful))


def clean_label(value: str, what: str) -> str:
    """A name or tag on one line, as typed."""
    label = " ".join(value.split())

    if not label:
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
