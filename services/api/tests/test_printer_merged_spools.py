"""The spools after a merge of prints that were confirmed (I450): the grams are back and nothing is
free for a new plate until the owner confirms the merged print.

Black A has 183 g with 174 g reserved, Black C 176 g with 162 g reserved.
"""

from uuid import UUID

import pytest

from filamentry.printer import filament_use
from tests.test_printer_results_support import Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]


def after_a_minute(workshop: Workshop) -> None:
    """The worker tells about every open print again."""
    filament_use.report_every_minute(workshop.factory)


def log_clip(workshop: Workshop, spool: str = "Black A", ended_at: str = "19:35") -> str:
    channel = 1 if spool == "Black A" else 3
    logged = workshop.log(
        name="Test clip",
        started_at="19:00",
        ended_at=ended_at,
        lines=[workshop.line(spool, "4", channel=channel)],
    )

    return str(logged["id"])


def clip_of_the_printer(workshop: Workshop, *, still_runs: bool) -> UUID:
    return workshop.observed(
        "Test clip", started="19:00", seen="19:20", ended=None if still_runs else "19:30"
    )


@pytest.mark.parametrize("still_runs", [True, False])
@pytest.mark.parametrize("spool", ["Black A", "Black C"])
def test_the_booked_grams_are_back_and_the_spools_of_both_prints_are_held(
    workshop: Workshop, spool: str, still_runs: bool
) -> None:
    observed = clip_of_the_printer(workshop, still_runs=still_runs)
    logged = log_clip(workshop, spool)
    full = {"Black A": 183, "Black C": 176}
    assert workshop.net(spool) == full[spool] - 4

    workshop.merge(observed, logged)

    for _ in range(2):
        assert {name: workshop.net(name) for name in full} == full
        assert workshop.new_plates("Black A", spool) == [0, 0]
        after_a_minute(workshop)

    merged = workshop.get(observed)
    assert (merged["owner_result"], merged["usage_confirmed"]) == (None, False)
    assert merged["waiting_because"] == "merged"
    proposal = workshop.form(observed)["proposal"]
    assert (proposal["result"], proposal["lines"][0]["grams"]) == ("good", "4")

    if still_runs:
        workshop.end(observed, "20:10")
        after_a_minute(workshop)
        assert workshop.new_plates("Black A", spool) == [0, 0]


@pytest.mark.parametrize("still_runs", [True, False])
def test_two_confirmed_prints_on_two_spools_both_give_back_what_they_booked(
    workshop: Workshop, still_runs: bool
) -> None:
    """The printer started the clip again, and the spool was changed in between."""
    first = workshop.observed("Test clip", started="19:00", ended="19:30")
    workshop.confirm(first, lines=[workshop.line("Black A", "6")])
    workshop.swap(1, "Black C", "19:30")
    second = workshop.observed(
        "Test clip again",
        started="19:31",
        seen="19:40",
        ended=None if still_runs else "20:10",
        possibly_the_same=True,
    )
    assert workshop.net("Black A") == 177

    workshop.merge(second, first)

    for _ in range(2):
        assert (workshop.net("Black A"), workshop.net("Black C")) == (183, 176)
        assert workshop.new_plates("Black A", "Black C") == [0, 0]
        after_a_minute(workshop)


def test_at_most_never_becomes_measured_when_the_end_moves_past_a_weighing(
    workshop: Workshop,
) -> None:
    observed = clip_of_the_printer(workshop, still_runs=False)
    logged = log_clip(workshop, ended_at="19:15")
    workshop.weigh("Black A", 180, "19:20")
    # The other record, which is open, ends after the weighing.
    assert at_most(workshop) == (180, True, 0)

    workshop.merge(observed, logged)

    for _ in range(2):
        assert at_most(workshop) == (180, True, 0)
        after_a_minute(workshop)

    workshop.confirm(observed, lines=[workshop.line("Black A", "4", after_weigh_in_g="1")])
    assert at_most(workshop)[:2] == (179, False)


def at_most(workshop: Workshop) -> tuple[object, bool, object]:
    """What is on Black A, whether that is "at most", and what new plates can get."""
    free = workshop.free("Black A")

    return free.net_g, free.is_upper_bound, free.new_plates_g
