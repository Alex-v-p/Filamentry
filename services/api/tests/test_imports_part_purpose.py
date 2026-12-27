"""The purpose that is suggested for a new part, from its name or that of its plate (D10)."""

import pytest

from filamentry.imports.part_purpose import (
    NewPart,
    PurposeFrom,
    SuggestedPurpose,
    purpose_in,
    suggest_purposes,
)
from filamentry.library.contracts import PartKind
from tests.test_imports_support import plate

NEEDED = SuggestedPurpose()
TEST_BY_NAME = SuggestedPurpose(PartKind.TEST, PurposeFrom.PART_NAME)


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Clip test", PartKind.TEST),
        ("TESTS", PartKind.TEST),
        ("Four-bay gauge", PartKind.TEST),
        ("fit_coupon.v2", PartKind.TEST),
        ("Calibration", PartKind.TEST),
        ("Optional test clip", PartKind.TEST),
        ("spare-clip", PartKind.OPTIONAL),
        ("latest", None),
        ("Contest frame", None),
        ("Frame", None),
    ],
)
def test_only_whole_words_say_something(name: str, kind: PartKind | None) -> None:
    assert purpose_in(name) is kind


def test_the_enclosure_gets_the_purposes_of_criterion_56() -> None:
    plates = [
        plate("01", "Fit tests", objects=["Clip test", "Sleeve test"]),
        plate("02", "Gauge", objects=["Four-bay gauge"]),
        plate("03", "Rails", objects=["Drive rail", "Drive rail"]),
        plate("04", "Frame", objects=["Frame"]),
        plate("12", "Optional nut holder", objects=["Nut holder"]),
    ]
    names = ["Clip test", "Sleeve test", "Four-bay gauge", "Drive rail", "Frame", "Nut holder"]
    found = suggest_purposes(
        [NewPart(name, [name]) for name in names], plates, has_needed_part=False
    )

    assert found == [
        TEST_BY_NAME,
        TEST_BY_NAME,
        TEST_BY_NAME,
        NEEDED,
        NEEDED,
        SuggestedPurpose(PartKind.OPTIONAL, PurposeFrom.PLATE_NAME),
    ]


def test_a_plate_with_two_parts_says_nothing_about_one_of_them() -> None:
    both = [plate("1", "Frame and test clip", objects=["Frame", "Clip"])]
    parts = [NewPart("Frame", ["Frame"]), NewPart("Clip", ["Clip"])]

    assert suggest_purposes(parts, both, has_needed_part=False) == [NEEDED, NEEDED]


def test_a_part_on_two_plates_gets_nothing_from_a_plate() -> None:
    plates = [
        plate("1", "Optional rail", objects=["Rail"]),
        plate("2", "Rail", objects=["Rail"]),
    ]

    assert suggest_purposes([NewPart("Rail", ["Rail"])], plates, has_needed_part=True) == [NEEDED]


@pytest.mark.parametrize("has_needed_part", [False, True])
def test_nothing_is_suggested_when_no_needed_part_would_be_left(has_needed_part: bool) -> None:
    [found] = suggest_purposes(
        [NewPart("Clip test", ["Clip test"])], [], has_needed_part=has_needed_part
    )

    assert found == (TEST_BY_NAME if has_needed_part else NEEDED)
