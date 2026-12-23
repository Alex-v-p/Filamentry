"""What a refusal may repeat, and how long a request waits for the database."""

from typing import Annotated

import pytest
from pydantic import BaseModel, Field, ValidationError, field_validator

from filamentry.core.database import get_engine
from filamentry.core.errors import _message_without_value

HIDDEN = "This value is not valid"


class Amounts(BaseModel):
    at_least: Annotated[int, Field(ge=1000)] = 1000
    weight: int = 0

    @field_validator("weight")
    @classmethod
    def refuse_heavy(cls, value: int) -> int:
        if value > 0:
            raise ValueError(f"{value}g is too heavy")

        return value


def _message(values: dict[str, int]) -> str:
    with pytest.raises(ValidationError) as refusal:
        Amounts.model_validate(values)

    return _message_without_value(refusal.value.errors()[0])


def test_a_value_that_is_only_part_of_a_limit_keeps_the_rule() -> None:
    assert _message({"at_least": 100}) == "Input should be greater than or equal to 1000"


def test_a_value_quoted_with_a_unit_is_hidden() -> None:
    assert _message({"weight": 100}) == HIDDEN


@pytest.mark.parametrize(
    "message",
    ["Input 100 is too low", "'100' is not allowed", "Not allowed: 100.", "Got 100, not more"],
)
def test_a_quoted_value_is_hidden(message: str) -> None:
    mistake = {"type": "some_rule", "msg": message, "input": 100}

    assert _message_without_value(mistake) == HIDDEN


def test_a_full_pool_gives_up_before_the_page_does() -> None:
    get_engine.cache_clear()

    assert get_engine().pool.timeout() == 5  # type: ignore[attr-defined]
