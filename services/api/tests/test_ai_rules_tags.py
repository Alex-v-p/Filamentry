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
    assert names(of_size(PartSize(Decimal(side)))) == expected


@pytest.mark.parametrize("side", [None, Decimal(0)])
def test_without_a_known_size_there_is_no_size_tag(side: Decimal | None) -> None:
    assert of_size(PartSize(side)) == ()


def test_an_assumed_unit_is_part_of_the_reason() -> None:
    (tag,) = of_size(PartSize(Decimal(27), is_unit_assumed=True))

    assert (tag.reason, tag.longest_side_mm) == (TagReason.LONGEST_SIDE, Decimal(27))
    assert tag.is_unit_assumed


def test_the_largest_part_decides() -> None:
    small = PartSize(Decimal(20))

    assert names(of_size(small, PartSize(Decimal(210)))) == ["large"]
    assert names(of_size(small, PartSize(Decimal(120)))) == []


def test_a_part_of_unknown_size_may_be_the_largest() -> None:
    unknown = PartSize(None)

    assert of_size(PartSize(Decimal(20)), unknown) == ()
    assert names(of_size(PartSize(Decimal(210)), unknown)) == ["large"]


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
