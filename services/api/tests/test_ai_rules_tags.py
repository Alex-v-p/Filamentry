"""The tags that rules suggest without AI (D8, "Suggested tags")."""

from decimal import Decimal

import pytest

from filamentry.ai.tag_rules import PartSize, RuleTag, TagFacts, TagReason, rule_tags

NOTHING_KNOWN = TagFacts(parts=(), materials=(), colours=None, plates=None)


def of_size(*parts: PartSize) -> tuple[RuleTag, ...]:
    return rule_tags(TagFacts(parts=parts, materials=(), colours=None, plates=None))


def names(tags: tuple[RuleTag, ...]) -> list[str]:
    return [tag.tag for tag in tags]


@pytest.mark.parametrize(
    ("side", "expected"),
    [
        ("27", ["small"]),
        ("50", ["small"]),
        ("50.001", []),
        ("200", []),
        ("200.001", ["large"]),
    ],
)
def test_exactly_50_mm_is_small_and_200_mm_is_not_large(side: str, expected: list[str]) -> None:
    assert names(of_size(PartSize(Decimal(side), "mm"))) == expected


@pytest.mark.parametrize(
    ("side", "unit", "expected"),
    [("2", "inch", []), ("1.9", "inch", ["small"]), ("5", "cm", ["small"]), ("1", "m", ["large"])],
)
def test_other_units_are_compared_in_millimetres(side: str, unit: str, expected: list[str]) -> None:
    assert names(of_size(PartSize(Decimal(side), unit))) == expected


def test_without_a_unit_there_is_no_size() -> None:
    assert of_size(PartSize(Decimal(27), None)) == ()


def test_an_assumed_unit_is_part_of_the_reason() -> None:
    (tag,) = of_size(PartSize(Decimal(27), "mm", is_unit_assumed=True))

    assert (tag.reason, tag.longest_side_mm) == (TagReason.LONGEST_SIDE, Decimal(27))
    assert tag.is_unit_assumed


def test_the_largest_part_decides() -> None:
    small = PartSize(Decimal(20), "mm")

    assert names(of_size(small, PartSize(Decimal(210), "mm"))) == ["large"]
    assert names(of_size(small, PartSize(Decimal(120), "mm"))) == []


def test_a_part_of_unknown_size_may_be_the_largest() -> None:
    unknown = PartSize(None, "mm")

    assert of_size(PartSize(Decimal(20), "mm"), unknown) == ()
    assert names(of_size(PartSize(Decimal(210), "mm"), unknown)) == ["large"]


def test_every_material_is_a_tag_once() -> None:
    facts = TagFacts(parts=(), materials=("PETG", "petg ", "PLA", " "), colours=None, plates=None)

    assert names(rule_tags(facts)) == ["PETG", "PLA"]


@pytest.mark.parametrize(
    ("colours", "expected"),
    [
        (None, []),
        ((), []),
        (("Black",), []),
        (("Black", "black"), []),
        (("Black", "White"), ["two colours"]),
        (("Black", "White", "Red"), ["multicolour"]),
    ],
)
def test_colours(colours: tuple[str, ...] | None, expected: list[str]) -> None:
    facts = TagFacts(parts=(), materials=(), colours=colours, plates=None)

    assert names(rule_tags(facts)) == expected


@pytest.mark.parametrize(
    ("plates", "expected"), [(None, []), (0, []), (1, []), (2, ["2 plates"]), (12, ["12 plates"])]
)
def test_plates_count_from_two_on(plates: int | None, expected: list[str]) -> None:
    facts = TagFacts(parts=(), materials=(), colours=None, plates=plates)

    assert names(rule_tags(facts)) == expected


def test_nothing_known_gives_no_tags() -> None:
    assert rule_tags(NOTHING_KNOWN) == ()
