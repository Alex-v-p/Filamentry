"""Leaving a spool of the form out is no answer about it (D4, criterion 58).

Clip prints from slot 1, 18:01 to 18:40. Black C was in it until Black A went in at 18:20.
"""

from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from filamentry.core.signals import Provenance
from filamentry.printer.form_places import FormPlaces
from filamentry.spools.contracts import SlotKind, UsageLine
from filamentry.spools.print_contracts import PrintSpool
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


def test_a_new_spool_names_the_unknown_one_and_leaves_the_known_one_open() -> None:
    """The slot is known by now, but the saved form still has its line "Unknown spool"."""
    in_slot, chosen = uuid4(), uuid4()
    form = FormPlaces(
        in_print=(PrintSpool(in_slot, SlotKind.FEEDER, 1, None, None),),
        saved=(UsageLine(None, 1, None, Provenance.MANUAL),),
    )
    line = UsageLine(chosen, 1, Decimal(9), Provenance.MANUAL)

    assert form.with_open_lines([line]) == (
        line,
        UsageLine(in_slot, 1, None, Provenance.MANUAL),
    )


@pytest.mark.parametrize("grams", ["9", None, "0"])
def test_unknown_spool_in_the_place_of_a_known_one(
    workshop: Workshop, clip: UUID, grams: str | None
) -> None:
    """Black A and Black C are changed to one line "Unknown spool", which can be either of them.
    0 g on it only says that there was no other spool, so then both still wait for their grams."""
    workshop.confirm(clip, lines=[workshop.line(None, grams)])

    assert workshop.new_plates("Black A", "Black C") == [0, 0]
    assert str(clip) in workshop.to_confirm()


def test_a_colour_of_the_plate_that_is_left_out_stays_open(workshop: Workshop) -> None:
    """The printer named no slots, so the form has the loaded spools that fit the plate."""
    workshop.model("Label")
    plate_id = workshop.two_colour_plate("Label", "01")

    with workshop.factory.begin() as session:
        scene = workshop._scene(session)
        label = scene.start_print("Label", started="18:01", seen="18:40")
        scene.end(label, "18:40")
        label_id = label.id

    workshop.link(label_id, plate_id)
    lines = workshop.form(label_id)["lines"]
    assert [line["spool"]["label"] for line in lines] == ["Black A", "White"]

    workshop.confirm(label_id, lines=[workshop.line("Black A", "2.1")])

    assert workshop.new_plates("White") == [0]
    assert str(label_id) in workshop.to_confirm()


def test_a_spool_that_is_replaced_on_its_line_is_answered(workshop: Workshop) -> None:
    clip = workshop.observed("Clip", started="18:01", ended="18:40")

    workshop.confirm(clip, lines=[workshop.line("Black C", "9")])

    assert workshop.new_plates("Black A", "Black C") == [9, 5]
    assert workshop.to_confirm() == {}
