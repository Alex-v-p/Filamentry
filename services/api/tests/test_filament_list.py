"""The list of spools: rows, filters, counts and what is in the way (G21; T4.2, T16.1, C13, C41)."""

from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.filament import service as filament
from filamentry.filament.schemas_list import FilamentList, ListView, SpoolRow, SpoolSort
from filamentry.filament.why_not_free import WhyNotFree
from filamentry.printer.contracts import AttemptState
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, WeighedWhen
from filamentry.spools.free_filament_types import (
    AmountCertainty,
    FreeUnknownUntil,
    HoldPhase,
)
from tests.filament_scene import Scene, at, enclosure_scene, follow

pytestmark = pytest.mark.postgres


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)

    return enclosure_scene(session)


def ask(scene: Scene, **view: object) -> FilamentList:
    return filament.list_filament(scene.session, ListView.model_validate(view))


def names(found: FilamentList) -> list[str]:
    return [row.spool.label for row in found.items]


def row_of(scene: Scene, name: str) -> SpoolRow:
    return next(row for row in ask(scene).items if row.spool.label == name)


# --- Rows -----------------------------------------------------------------------------------------


def test_every_figure_of_a_spool_comes_apart(scene: Scene) -> None:
    """T4.2: 356 g on the scale, 201 g empty."""
    row = row_of(scene, "Black B")

    assert row.last_weighing is not None
    assert (row.last_weighing.gross_g, row.last_weighing.tare_g) == (Decimal(359), Decimal(201))
    assert row.last_weighing.is_whole_story
    assert (row.amount.net_g, row.amount.reserved_g, row.amount.free_g) == (
        Decimal(158),
        Decimal(150),
        Decimal(8),
    )
    assert row.amount.expected_left_g == Decimal("22.77")
    assert (row.reserved_plates, row.slot) == (1, None)


def test_a_spool_in_the_running_print_was_weighed_before_it(scene: Scene) -> None:
    label = scene.start_print("Two-tone label", 1, 2)
    row = row_of(scene, "Black A")

    assert row.is_before_running_print and row.why_not_free is WhyNotFree.PRINT_RUNNING
    assert not row_of(scene, "Black B").is_before_running_print

    spools.record_reading(
        scene.session,
        OWNER,
        scene.spools["Black A"],
        NewReading(
            gross_g=Decimal(388),
            measured_at=at("18:12"),
            when=WeighedWhen.AFTER_START,
            during_attempt_id=label.id,
        ),
    )
    row = row_of(scene, "Black A")
    assert not row.is_before_running_print
    assert row.last_weighing is not None and row.last_weighing.during_print
    assert row.amount.certainty is AmountCertainty.AT_MOST and row.needs_weighing


def test_a_weighing_without_an_empty_weight_is_shown_as_waiting(scene: Scene) -> None:
    sage = scene.add("Sage 1", None, material="PLA")
    assert row_of(scene, "Sage 1").last_weighing is None

    spools.record_reading(scene.session, OWNER, sage, NewReading(gross_g=Decimal(640)))
    row = row_of(scene, "Sage 1")

    assert row.last_weighing is not None and row.last_weighing.empty_weight_missing
    assert (row.last_weighing.gross_g, row.amount.net_g) == (Decimal(640), None)


# --- Search, filters and order --------------------------------------------------------------------


@pytest.mark.parametrize("text", ["B-02", "b02", "b 02", "black b", "petg black b"])
def test_t16_a_spool_is_found_by_its_code_and_by_words_in_any_order(
    scene: Scene, text: str
) -> None:
    """Black B has the second code of its letter."""
    assert "Black B" in names(ask(scene, q=text))


def test_a_code_without_its_dash_finds_only_that_spool(scene: Scene) -> None:
    assert names(ask(scene, q="b02")) == names(ask(scene, q="B-02")) == ["Black B"]


def test_filters_narrow_and_their_values_widen(scene: Scene) -> None:
    scene.add("Orange 1", 612, material="PLA")

    assert names(ask(scene, material=["petg"], colour=["White", "Orange"])) == ["White"]
    assert names(ask(scene, colour=["White", "Orange"], sort="name")) == ["Orange 1", "White"]
    assert names(ask(scene, loaded=True, sort="name")) == ["Black A", "White"]


def test_counts_follow_the_search_and_the_other_choices(scene: Scene) -> None:
    scene.add("Orange 1", 612, material="PLA")
    choices = ask(scene, material=["PETG"], colour=["Black"]).choices

    assert [(one.value, one.count) for one in choices.materials] == [("PETG", 3)]
    assert [(one.value, one.count) for one in choices.colours] == [("Black", 3), ("White", 1)]
    assert choices.everything == 5


def test_the_free_filter_goes_by_what_is_shown(scene: Scene) -> None:
    """A rough amount passes; a spool that is short, or unknown, doesn't."""
    scene.add("Black E", 500, rough=True)
    scene.add("Black F", None)
    scene.reserve("Black C", "Extra", "14", "10")
    spools.record_reading(
        scene.session, OWNER, scene.spools["Black B"], NewReading(gross_g=Decimal(340))
    )

    assert names(ask(scene, free="0", sort="name")) == ["Black A", "Black C", "Black E", "White"]
    assert names(ask(scene, free="19", sort="name")) == ["Black E", "White"]


@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        (SpoolSort.PLAN, ["Black A", "Black B", "White", "Aqua", "Grey"]),
        (SpoolSort.NAME, ["Aqua", "Black A", "Black B", "Grey", "White"]),
        (SpoolSort.FREE, ["Aqua", "White", "Black A", "Black B", "Grey"]),
        (SpoolSort.LEAST, ["Black B", "Black A", "White", "Aqua", "Grey"]),
        (SpoolSort.ADDED, ["Grey", "Aqua", "White", "Black B", "Black A"]),
    ],
)
def test_the_order(scene: Scene, sort: SpoolSort, expected: list[str]) -> None:
    """Grey was never weighed, so it comes last when sorting by grams."""
    scene.add("Aqua", 900, colour="Blue")
    scene.add("Grey", None)
    found = names(ask(scene, sort=sort))

    assert [name for name in found if name != "Black C"] == expected


# --- The total ------------------------------------------------------------------------------------


def test_the_total_rounds_every_spool_down_and_names_what_it_leaves_out(scene: Scene) -> None:
    """D4, "Totals": Black A isn't counted, a print is using it."""
    scene.start_print("Hook", 1)
    scene.add("Black E", "20.9")
    scene.reserve("Black B", "Too much", "8", "4")
    total = ask(scene, colour=["Black"]).free_total

    assert total is not None
    # B 0 g, C 14 g and E 20 g.
    assert (total.free_g, total.most_on_one_g, total.is_about) == (Decimal(34), Decimal(20), False)
    assert [(one.spool.label, one.reason) for one in total.not_counted] == [
        ("Black A", WhyNotFree.PRINT_RUNNING)
    ]


def test_there_is_no_total_for_several_kinds_or_without_a_filter(scene: Scene) -> None:
    assert ask(scene).free_total is None
    assert ask(scene, material=["PETG"]).free_total is None


def test_a_rough_amount_makes_the_total_about(scene: Scene) -> None:
    scene.add("Orange 1", 300, rough=True)
    total = ask(scene, q="orange").free_total

    assert total is not None and total.is_about


# --- What is in the way ---------------------------------------------------------------------------


def test_each_print_that_keeps_whole_spools_is_told_once(scene: Scene) -> None:
    label = scene.start_print("Two-tone label", 1, 2)
    [found] = ask(scene).in_the_way

    assert (found.name, found.phase, found.has_unknown_spool) == (
        "Two-tone label",
        HoldPhase.RUNNING,
        False,
    )
    assert {one.label for one in found.spools} == {"Black A", "White"}

    scene.end(label)
    scene.confirm(label, {"Black A": "9", "White": None})
    [found] = ask(scene).in_the_way
    assert found.phase is HoldPhase.GRAMS_UNKNOWN
    assert [one.label for one in found.spools] == ["White"]

    white = row_of(scene, "White")
    assert white.why_not_free is WhyNotFree.GRAMS_UNKNOWN
    assert white.amount.free_unknown_until is FreeUnknownUntil.WEIGHED


def test_a_print_from_an_unknown_slot_names_what_it_may_use(scene: Scene) -> None:
    scene.start_print("Test clip", 4)
    [found] = ask(scene).in_the_way

    assert found.spools == [] and found.has_unknown_spool
    assert {one.label for one in found.may_use} == {"Black B", "Black C"}
    assert found.unknown_slot is not None and found.unknown_slot.channel == 4
    assert row_of(scene, "Black B").why_not_free is WhyNotFree.PRINT_MAY_USE


# --- Used up, and samples beside your own ---------------------------------------------------------


def test_used_up_spools_follow_the_list_only_when_asked(scene: Scene) -> None:
    for name in ("Orange 1", "Orange 2"):
        spools.retire_spool(scene.session, OWNER, scene.add(name, 5))

    found = ask(scene)
    assert (found.used_up_count, found.used_up, found.spools_in_use) == (2, [], 4)

    # The newest first, and only those that the search finds.
    shown = ask(scene, usedup=True)
    assert [one.spool.label for one in shown.used_up] == ["Orange 2", "Orange 1"]
    assert ask(scene, q="white").used_up_count == 0
    assert ask(scene, free="0").used_up_count == 0


def test_c41_with_a_spool_of_your_own_every_count_leaves_the_samples_out(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    follow(monkeypatch, is_demo=True)
    demo = enclosure_scene(session, is_demo=True)
    before = ask(demo)
    assert (before.counts_own_only, before.choices.everything) == (False, 4)

    demo.add("Own black", 500, is_sample=False)
    found = ask(demo)

    assert (found.counts_own_only, found.choices.everything, found.sample_spools) == (True, 1, 4)
    assert (found.spools_in_use, len(found.items)) == (1, 5)
    # Only sample spools match.
    white = ask(demo, colour=["White"])
    assert (white.matching, white.matching_samples) == (0, 1)
    assert white.choices.colours == found.choices.colours


def test_an_ended_print_that_waits_counts_as_not_confirmed(scene: Scene) -> None:
    scene.end(scene.start_print("Hook", 1), state=AttemptState.FAILED)

    assert row_of(scene, "Black A").why_not_free is WhyNotFree.PRINT_NOT_CONFIRMED
