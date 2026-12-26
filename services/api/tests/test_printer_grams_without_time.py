"""An estimate with grams and without a print time, for a print outside the plan (D4, criterion 55).

The time says nothing about filament, so the known grams are held, filled in and accepted. Only when
the figures would be current with a time.
"""

from decimal import Decimal
from uuid import UUID

import pytest

from filamentry.activity.contracts import OWNER
from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    ChannelRequirement,
    EstimateState,
    NewPlate,
    NotPlannable,
    PlateChange,
    PlateContent,
)
from tests.test_printer_results_support import Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]

BLACK = ChannelRequirement(1, "PETG", "Black", None, Decimal("21.54"))


def plate_of(workshop: Workshop, *channels: ChannelRequirement) -> UUID:
    model_id = workshop.model("Clip")

    with workshop.factory.begin() as session:
        contents = (PlateContent(workshop.revisions["Clip"], 1),)

        return imports.create_plate(
            session, OWNER, NewPlate(model_id, "Clip", contents, channels=channels)
        )


def set_nozzle(workshop: Workshop, plate_id: UUID, *sizes: str) -> None:
    for size in sizes:
        with workshop.factory.begin() as session:
            imports.change_plate(session, OWNER, plate_id, PlateChange(nozzle_mm=Decimal(size)))


def test_known_grams_are_held_filled_in_and_accepted(workshop: Workshop) -> None:
    plate_id = plate_of(workshop, BLACK)
    clip = workshop.observed("Clip", started="19:45", plate_id=plate_id)
    # 27 g for this print, beside the 174 g of the plan.
    assert workshop.reserved("Black A") == 201
    assert not workshop.is_held_whole("Black A")

    with workshop.factory() as session:
        # The plate itself still can't be planned.
        found = imports.figures_for_new_plan(session, [plate_id])[plate_id]
        assert found == NotPlannable(plate_id, EstimateState.INCOMPLETE)

    workshop.end(clip, "21:54")
    [line] = workshop.form(clip)["lines"]
    assert line["suggested_g"] == "21.54"
    assert workshop.to_confirm() == {str(clip): None}

    workshop.accept()
    assert workshop.net("Black A") == Decimal("161.46")


def test_old_grams_hold_the_whole_spool_and_leave_the_field_empty(workshop: Workshop) -> None:
    plate_id = plate_of(workshop, BLACK)
    # The first one only fills in what nobody knew.
    set_nozzle(workshop, plate_id, "0.4", "0.6")
    clip = workshop.observed("Clip", started="19:45", ended="21:54", plate_id=plate_id)

    assert workshop.is_held_whole("Black A")
    [line] = workshop.form(clip)["lines"]
    assert line["suggested_g"] is None
    assert workshop.to_confirm()[str(clip)] is not None


def test_a_missing_colour_counts_for_that_colour_only(workshop: Workshop) -> None:
    white = ChannelRequirement(2, "PETG", "White", None, None)
    plate_id = plate_of(workshop, BLACK, white)
    clip = workshop.observed("Clip", 1, 2, started="19:45", ended="21:54", plate_id=plate_id)

    assert not workshop.is_held_whole("Black A")
    assert workshop.reserved("Black A") == 201
    assert workshop.is_held_whole("White")
    lines = {one["spool"]["label"]: one["suggested_g"] for one in workshop.form(clip)["lines"]}
    assert lines == {"Black A": "21.54", "White": None}
    # It needs a number from the owner.
    assert workshop.to_confirm()[str(clip)] is not None
