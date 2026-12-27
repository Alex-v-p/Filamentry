from datetime import UTC, datetime

import pytest

from filamentry.imports.folders.intervals import next_check
from filamentry.imports.folders.schemas import CheckInterval


@pytest.mark.parametrize(
    ("after", "at"),
    [
        # 03:00 in Brussels is 02:00 UTC in winter and 01:00 in summer.
        (datetime(2026, 1, 15, 1, 59, tzinfo=UTC), datetime(2026, 1, 15, 2, tzinfo=UTC)),
        (datetime(2026, 1, 15, 2, 0, tzinfo=UTC), datetime(2026, 1, 16, 2, tzinfo=UTC)),
        (datetime(2026, 7, 1, 12, 0, tzinfo=UTC), datetime(2026, 7, 2, 1, tzinfo=UTC)),
        # The night in which the clock goes forward, and the one in which it goes back.
        (datetime(2026, 3, 28, 12, 0, tzinfo=UTC), datetime(2026, 3, 29, 1, tzinfo=UTC)),
        (datetime(2026, 10, 24, 12, 0, tzinfo=UTC), datetime(2026, 10, 25, 2, tzinfo=UTC)),
    ],
)
def test_once_a_day_is_at_three_on_the_local_clock(after: datetime, at: datetime) -> None:
    assert next_check(CheckInterval.DAY, after) == at


def test_the_others_count_from_the_last_check() -> None:
    after = datetime(2026, 1, 15, 12, tzinfo=UTC)

    assert next_check(CheckInterval.THIRTY_MINUTES, after) == datetime(
        2026, 1, 15, 12, 30, tzinfo=UTC
    )
