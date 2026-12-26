"""Which filaments the paint on an object uses. Synthetic strokes, not from a real file."""

from pathlib import Path

import pytest

from filamentry.imports.parsing.document import parse_document
from filamentry.imports.parsing.model3mf import painted_slots
from filamentry.imports.parsing.types import ParseLimits
from tests.parsing_samples import ComparedPlate, compared_plate


@pytest.mark.parametrize(
    ("stroke", "slots"),
    [
        ("4", {1}),
        ("8", {2}),
        ("0C", {3}),
        ("1C", {4}),
        ("0", set()),
        # Split in two: one half in slot 2, the other not painted. Then in slots 1 and 4.
        ("081", {2}),
        ("1C41", {1, 4}),
        ("not paint", set()),
        ("", set()),
        ("C", {3}),
    ],
)
def test_the_slots_in_a_stroke(stroke: str, slots: set[int]) -> None:
    assert painted_slots(stroke) == slots


@pytest.mark.parametrize(("paint", "used"), [("", [1]), ('paint_color="8"', [1, 2])])
def test_a_painted_filament_is_used_by_a_project_that_is_not_sliced(
    tmp_path: Path, paint: str, used: list[int]
) -> None:
    path = compared_plate(tmp_path / "painted.3mf", ComparedPlate(paint=paint, slots=(1,)))
    [plate] = parse_document(path, "painted.3mf", tmp_path, ParseLimits()).plates

    assert [one.channel for one in plate.filaments if one.is_used] == used
    assert len(plate.filaments) == 2
