import pytest
from pydantic import BaseModel
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.core.idempotency import run_once

pytestmark = pytest.mark.postgres


class Result(BaseModel):
    number: int


def test_a_repeated_key_returns_the_first_result(session: Session) -> None:
    calls: list[int] = []

    def operation() -> Result:
        calls.append(1)
        return Result(number=len(calls))

    def run(request: dict[str, int]) -> Result:
        return run_once(
            session,
            scope="test",
            key="key-0001",
            request=request,
            result_type=Result,
            operation=operation,
        )

    assert run({"a": 1}) == run({"a": 1}) == Result(number=1)
    assert len(calls) == 1

    with pytest.raises(ConflictError):
        run({"a": 2})
