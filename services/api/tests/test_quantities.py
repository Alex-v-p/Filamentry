from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError

from filamentry.core.quantities import Grams, UtcInstant


class Sample(BaseModel):
    grams: Grams | None
    at: UtcInstant | None = None


def test_grams_travel_as_exact_strings() -> None:
    assert Sample(grams=Decimal("12.50")).model_dump_json() == '{"grams":"12.5","at":null}'
    assert Sample(grams=Decimal("1200")).model_dump_json() == '{"grams":"1200","at":null}'
    assert Sample.model_validate_json('{"grams":"0.1"}').grams == Decimal("0.1")


def test_unknown_grams_stay_unknown() -> None:
    assert Sample.model_validate_json('{"grams":null}').grams is None


@pytest.mark.parametrize("value", ["-1", "0.0001", "NaN", "Infinity"])
def test_impossible_grams_are_refused(value: str) -> None:
    with pytest.raises(ValidationError):
        Sample.model_validate({"grams": value})


def test_instants_need_a_timezone_and_become_utc() -> None:
    brussels = datetime(2026, 1, 15, 18, tzinfo=timezone(timedelta(hours=1)))

    assert Sample(grams=None, at=brussels).model_dump_json().endswith('"2026-01-15T17:00:00Z"}')

    with pytest.raises(ValidationError):
        Sample.model_validate({"grams": None, "at": "2026-01-15T18:00:00"})
