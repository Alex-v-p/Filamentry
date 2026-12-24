"""Checks and small conversions that every operation of this module shares."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from filamentry.activity.sentences import change
from filamentry.core.errors import InvalidInputError
from filamentry.core.quantities import GRAM_DIGITS, GRAM_PLACES, format_decimal

# A phone clock that runs slightly ahead is not a mistake of the owner.
_CLOCK_TOLERANCE = timedelta(minutes=2)

_SMALLEST_GRAMS = Decimal(1).scaleb(-GRAM_PLACES)
_TOO_MANY_GRAMS = Decimal(10) ** (GRAM_DIGITS - GRAM_PLACES)


def exact_grams(value: Decimal, name: str) -> Decimal:
    """Refuses what the database would silently round."""
    fits = value.is_finite() and abs(value) < _TOO_MANY_GRAMS

    if not fits or value != value.quantize(_SMALLEST_GRAMS):
        raise InvalidInputError(f"The {name} must be a weight with at most {GRAM_PLACES} decimals.")

    return value


def less_empty_spool(gross_g: Decimal, tare_g: Decimal) -> Decimal:
    """What a weight on the scale says is on the spool. Below 0: less than the empty spool."""
    return gross_g - tare_g


def not_negative_grams(value: Decimal, name: str) -> Decimal:
    if exact_grams(value, name) < 0:
        raise InvalidInputError(f"The {name} cannot be less than 0 g.")

    return value


def past_instant(value: datetime | None, now: datetime) -> datetime:
    """The time the owner stated, or now. A time in the future is refused."""
    if value is None:
        return now
    if value.tzinfo is None:
        raise InvalidInputError("The time needs a timezone.")
    if value > now + _CLOCK_TOLERANCE:
        raise InvalidInputError("This time is in the future.", code="time_in_future")

    return min(value, now)


def grams_text(value: Decimal) -> str:
    return f"{format_decimal(value)} g"


def grams_change(before: Decimal | None, after: Decimal | None) -> dict[str, Any]:
    """One value of ``ActivityEvent.changes``."""
    return change(
        None if before is None else format_decimal(before),
        None if after is None else format_decimal(after),
        "g",
    )
