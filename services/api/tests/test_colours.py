"""Colours are compared by name; a code gets the name of the swatch that looks most like it."""

import pytest

from filamentry.core.colours import SWATCHES, colour_name


@pytest.mark.parametrize("name", SWATCHES)
def test_a_swatch_is_its_own_nearest(name: str) -> None:
    assert colour_name(None, SWATCHES[name]) == name


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("#000000", "Black"),
        ("#FFFFFF", "White"),
        ("ff0000", "Red"),
        # Slicers put the opacity behind it.
        ("#2060B0FF", "Blue"),
        ("#FFFF00", "Yellow"),
        ("#808080", "Grey"),
    ],
)
def test_a_code_gets_the_nearest_name(code: str, expected: str) -> None:
    assert colour_name(None, code) == expected


def test_a_given_name_wins_and_unknown_stays_unknown() -> None:
    assert colour_name(" Galaxy  black ", "#FFFFFF") == "Galaxy black"
    assert colour_name(None, None) is None
    assert colour_name(" ", "not a code") is None
