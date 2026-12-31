"""Turns untrusted text into clean values. Anything unusable becomes None, never a default."""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

NAME_LENGTH = 255
TEXT_LENGTH = 10_000

_MAX_GRAMS = Decimal(1_000_000)
_MAX_SECONDS = 10 * 365 * 24 * 3600
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_COLOUR = re.compile(r"#([0-9A-Fa-f]{6})(?:[0-9A-Fa-f]{2})?")
_DURATION = re.compile(r"(?:(\d+)d\s*)?(?:(\d+)h\s*)?(?:(\d+)m\s*)?(?:(\d+)s)?")
_MILLIGRAM = Decimal("0.001")


def clean_text(value: object, length: int = NAME_LENGTH) -> str | None:
    """Plain text on one line for names; longer texts keep their line breaks."""
    if not isinstance(value, str):
        return None

    text = _CONTROL_CHARACTERS.sub("", value)

    if length <= NAME_LENGTH:
        text = " ".join(text.split())

    return text.strip()[:length] or None


def to_decimal(value: object) -> Decimal | None:
    """A finite, non-negative number of a sensible size, rounded to three places."""
    if not isinstance(value, str) or len(value) > 40:
        return None

    try:
        number = Decimal(value.strip())

        if not number.is_finite() or not 0 <= number <= _MAX_GRAMS:
            return None

        return number.quantize(_MILLIGRAM, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None


def to_positive_decimal(value: object) -> Decimal | None:
    """For totals: a sliced plate cannot use nothing, so a written 0 means "not calculated"."""
    number = to_decimal(value)

    return number if number else None


def to_used_grams(
    grams: Decimal | None, metres: Decimal | None, *, used: bool = False
) -> Decimal | None:
    """One filament's grams. A written 0 counts only for a filament the file shows as unused:
    no length was fed (0 m, not merely absent) and nothing marks it as used."""
    if grams == 0 and (used or metres != 0):
        return None

    return grams


def to_seconds(value: object) -> int | None:
    number = to_positive_decimal(value)

    if number is None or number > _MAX_SECONDS:
        return None

    # Less than one second is not a print time either.
    return int(number) or None


def duration_to_seconds(value: str) -> int | None:
    """Reads the slicer's "1d 2h 3m 4s" form."""
    value = value.strip()
    if len(value) > 40:
        return None

    match = _DURATION.fullmatch(value)

    if match is None:
        return None

    days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    total = days * 86400 + hours * 3600 + minutes * 60 + seconds

    return total if 0 < total <= _MAX_SECONDS else None


def to_colour(value: object) -> str | None:
    if not isinstance(value, str):
        return None

    match = _COLOUR.fullmatch(value.strip())

    return f"#{match.group(1).upper()}" if match else None
