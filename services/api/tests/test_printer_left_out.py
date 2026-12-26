"""Leaving a spool of the form out is no answer about it (D4, criterion 58).

Clip prints from slot 1, 18:01 to 18:40. Black C was in it until Black A went in at 18:20.
"""

from uuid import UUID

import pytest

from tests.test_printer_results_support import Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]


@pytest.fixture
def clip(workshop: Workshop) -> UUID:
    workshop.swap(1, "Black C", "17:00")
    workshop.swap(1, "Black A", "18:20")

    return workshop.observed("Clip", started="18:01", ended="18:40")


@pytest.mark.parametrize("left_out", ["Black A", "Black C"])
def test_a_spool_of_the_form_that_is_left_out_stays_open(
    workshop: Workshop, clip: UUID, left_out: str
) -> None:
    [named] = {"Black A", "Black C"} - {left_out}

    workshop.confirm(clip, lines=[workshop.line(named, "9")])

    assert workshop.new_plates(left_out) == [0]
    assert str(clip) in workshop.to_confirm()

    # Saving the same again is no answer either.
    lines = [workshop.line(named, "9")]
    number = workshop.get(clip)["settlement_number"]
    workshop.confirm(clip, lines=lines, corrects=number)
    assert workshop.new_plates(left_out) == [0]

    lines.append(workshop.line(left_out, "0"))
    number = workshop.get(clip)["settlement_number"]
    workshop.confirm(clip, lines=lines, corrects=number)
    assert workshop.new_plates("Black C") == [14 if left_out == "Black C" else 5]
    assert workshop.to_confirm() == {}


def test_an_open_spool_is_left_out_when_the_swap_was_corrected_before_saving(
    workshop: Workshop,
) -> None:
    """The slot had Black A from the start, as "Since when" said until the print was confirmed."""
    workshop.swap(1, "Black C", "17:00")
    workshop.swap(1, "Black A", "17:30")
    clip = workshop.observed("Clip", started="18:01", ended="18:40")
    workshop.confirm(clip, lines=[workshop.line("Black A", "9")])
    workshop.swap(1, "Black A", "18:20")
    workshop.read_usage_again(clip)
    assert workshop.new_plates("Black C") == [0]

    number = workshop.get(clip)["settlement_number"]
    workshop.confirm(clip, lines=[workshop.line("Black A", "8")], corrects=number)

    assert workshop.new_plates("Black C") == [0]
    assert str(clip) in workshop.to_confirm()


def test_a_spool_that_is_replaced_on_its_line_is_answered(workshop: Workshop) -> None:
    clip = workshop.observed("Clip", started="18:01", ended="18:40")

    workshop.confirm(clip, lines=[workshop.line("Black C", "9")])

    assert workshop.new_plates("Black A", "Black C") == [9, 5]
    assert workshop.to_confirm() == {}
