"""Exact quantities shared by the API, the database and the planner.

Grams are fixed-precision decimals (never floats) and travel as JSON strings; durations are
integer seconds with an ``_s`` suffix. ``None`` always means unknown and is never replaced by 0.
"""

from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, Field, PlainSerializer, WithJsonSchema

GRAM_DIGITS = 12
GRAM_PLACES = 3


def format_decimal(value: Decimal) -> str:
    """Plain notation without a trailing fraction of zeros: ``12.5``, ``584``."""
    text = format(value, "f")

    return text.rstrip("0").rstrip(".") if "." in text else text


def ceil_grams(value: Decimal) -> Decimal:
    return value.to_integral_value(rounding=ROUND_CEILING)


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


_GRAMS_SCHEMA = {
    "type": "string",
    "format": "decimal",
    "pattern": r"^-?\d+(\.\d{1,3})?$",
    "examples": ["12.5"],
}

SignedGrams = Annotated[
    Decimal,
    Field(max_digits=GRAM_DIGITS, decimal_places=GRAM_PLACES, allow_inf_nan=False),
    PlainSerializer(format_decimal, return_type=str, when_used="json"),
    WithJsonSchema(_GRAMS_SCHEMA),
]
Grams = Annotated[SignedGrams, Field(ge=0)]
Seconds = Annotated[int, Field(ge=0)]
UtcInstant = Annotated[AwareDatetime, AfterValidator(_to_utc)]
