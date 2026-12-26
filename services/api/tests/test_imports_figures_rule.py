"""Single rules of "When figures count as current": the 26 rows, the states, the places."""

from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from filamentry.imports.figures.compare import compare
from filamentry.imports.figures.events import (
    ContentsSet,
    FiguresCompleted,
    FiguresTyped,
    FileJoined,
    FileReadAgain,
    LastPrintRecorded,
    ShapeGiven,
    UnitChanged,
)
from filamentry.imports.figures.facts import (
    FigureSet,
    Line,
    Origin,
    Placement,
    PlateFacts,
    PlateFilament,
    PlateObject,
    ShapeAnswer,
)
from filamentry.imports.figures.place import ChoiceReason, Place
from filamentry.imports.figures.rows import Row
from filamentry.imports.figures.state import State
from tests.test_imports_figures_support import (
    PlateStory,
    black,
    facts,
    lines,
    notes,
    on,
    stl,
    thing,
)

DOWN = (Decimal(0), Decimal(0), Decimal(-1))
ON_ITS_SIDE = (Decimal(1), Decimal(0), Decimal(0))


def scaled(factor: str, down: Any = DOWN) -> PlateObject:
    factors = (Decimal(factor),) * 3

    return replace(thing(), placements=(Placement(1, factors, down, f"round at {factor}"),))


def two_filaments(**settings: str) -> PlateFacts:
    plate = facts(filament=None, without=(), **settings)
    white = replace(black(colour="White"), channel=2)

    return replace(plate, filaments=(black(), white))


def with_filament(**settings: str) -> PlateFacts:
    return facts(
        filament=replace(black(), settings={"flow": "0.95", "volume_speed": "16"} | settings)
    )


@pytest.mark.parametrize(
    ("row", "now", "made_for"),
    [
        (Row.SHAPE, facts(thing("other")), facts()),
        (Row.SCALE, facts(scaled("1.05")), facts(scaled("1"))),
        (Row.DIRECTION, facts(scaled("1", ON_ITS_SIDE)), facts(scaled("1"))),
        (Row.COPIES, facts(thing(copies=3)), facts(thing(copies=2))),
        (Row.PRINTER, facts(printer="other"), facts()),
        (Row.NOZZLE, facts(nozzle="0.6"), facts()),
        (Row.MATERIAL, facts(filament=black("PLA")), facts()),
        (Row.COLOUR, facts(filament=black(colour="White")), facts()),
        (Row.LAYER_HEIGHT, facts(first_layer_height="0.3"), facts()),
        (Row.WALLS, facts(walls="4"), facts()),
        (Row.TOP_BOTTOM_LAYERS, facts(bottom_layers="5"), facts()),
        (Row.INFILL, facts(infill="25"), facts()),
        (Row.INFILL_PATTERN, facts(infill_pattern="gyroid"), facts()),
        (Row.SUPPORTS, facts(supports="on"), facts()),
        (Row.PAINTED_SUPPORTS, facts(thing(painted_supports="paint")), facts()),
        (Row.BRIM_RAFT, facts(raft_layers="2"), facts()),
        (Row.PAINTED_COLOURS, facts(thing(painted_colours="paint")), facts()),
        (Row.SPEEDS, facts(speed_travel="300"), facts()),
        (Row.OBJECT_SETTINGS, facts(thing(settings={"walls": "6"})), facts()),
        (Row.LINE_WIDTH, facts(line_width_top="0.5"), facts()),
        (Row.FLOW, with_filament(flow="0.98"), facts()),
        (Row.HEIGHT_PROFILE, facts(thing(height_profile="profile")), facts()),
        (Row.VOLUME_SPEED, with_filament(volume_speed="12"), facts()),
        (Row.IRONING, facts(ironing="top"), facts()),
        (Row.PRIME_TOWER, two_filaments(prime_tower="on"), two_filaments()),
        (Row.PRINT_ORDER, facts(print_order="by object"), facts()),
    ],
    ids=lambda value: value.code if isinstance(value, Row) else "",
)
def test_each_of_the_26_rows_makes_figures_old(
    row: Row, now: PlateFacts, made_for: PlateFacts
) -> None:
    assert [one.row for one in compare(now, made_for).differences] == [row]


def test_a_value_that_is_not_used_is_neither_missing_nor_different() -> None:
    hollow = facts(infill="0", infill_pattern="grid")
    other = facts(infill="0", without=("infill_pattern",))
    assert compare(hollow, other).is_same

    # One filament has no use for a prime tower.
    assert compare(facts(prime_tower="on"), facts()).is_same


def test_two_copies_can_lie_differently() -> None:
    def pair(*sides: Any) -> PlateFacts:
        placements = tuple(Placement(1, down=side, placed_shape="round") for side in sides)

        return facts(replace(thing(), placements=placements))

    assert compare(pair(DOWN, ON_ITS_SIDE), pair(ON_ITS_SIDE, DOWN)).is_same
    assert not compare(pair(DOWN, ON_ITS_SIDE), pair(DOWN, DOWN)).is_same


def test_a_shape_that_one_file_scaled_is_the_same_as_the_scaled_shape() -> None:
    scaled_in_slicer = facts(scaled("1.05"))
    drawn_larger = facts(
        replace(
            thing("larger"), placements=(Placement(1, down=DOWN, placed_shape="round at 1.05"),)
        )
    )

    assert compare(scaled_in_slicer, drawn_larger).is_same


def test_a_plate_without_a_project_only_knows_shape_scale_and_copies() -> None:
    plate = PlateFacts((stl(),))
    assert not compare(plate, facts()).missing_on_one_side
    assert compare(plate, facts()).differences == ()

    [difference] = compare(plate, facts(scaled("1.05"))).differences
    assert (difference.row, difference.now, difference.made_for) == (Row.SCALE, "100", "105")


def test_the_number_of_a_filament_is_not_compared() -> None:
    in_slot_3 = facts(filament=replace(black(), channel=3))

    assert compare(in_slot_3, facts()).is_same


def test_a_filament_that_the_project_only_has_is_not_missing() -> None:
    painted = facts()
    spare = PlateFilament("PLA", "Red", 2, is_used=False)

    assert compare(replace(painted, filaments=(black(), spare)), facts()).is_same


# --- Incomplete and conflicts ---------------------------------------------------------------------


def test_unknown_grams_make_figures_incomplete_and_not_used_does_not() -> None:
    story = PlateStory(is_project=False)
    known = Line(1, Decimal(15), "PETG", "Black")

    for name, second, expected in (
        ("unknown", Line(2, None, "PETG", "White"), State.INCOMPLETE),
        ("not used", Line(2, None, "PETG", "White", not_used=True), State.CURRENT),
    ):
        figures = FigureSet(id=name, origin=Origin.TYPED, lines=(known, second), duration_s=60)
        story.add(FiguresTyped(figures))
        assert story.of(name) is expected


def test_two_totals_keep_figures_incomplete_until_the_owner_picks_one() -> None:
    story = PlateStory(is_project=False)
    figures = FigureSet(
        id="a.3mf",
        origin=Origin.PROJECT_3MF,
        made_for=facts(),
        lines=lines("18.5"),
        duration_s=60,
        has_conflict=True,
        file="a.3mf",
    )
    story.add(FileJoined("a.3mf", figures=figures))
    assert story.in_use == ("a.3mf", State.INCOMPLETE)

    story.add(FiguresCompleted("a.3mf", lines("20"), None, 60))
    assert story.in_use == ("a.3mf", State.CURRENT)


KNOWN = Line(1, Decimal(15), "PETG", "Black")
UNKNOWN = Line(2, None, "PETG", "White")


@pytest.mark.parametrize(
    ("missing", "of_known", "of_all"),
    [
        ({"duration_s": None}, State.CURRENT, State.CURRENT),
        ({"has_time_conflict": True}, State.CURRENT, State.CURRENT),
        ({"lines": (KNOWN, UNKNOWN)}, State.CURRENT, State.INCOMPLETE),
        ({"lines": (UNKNOWN,)}, State.INCOMPLETE, State.INCOMPLETE),
        ({"has_conflict": True}, State.INCOMPLETE, State.INCOMPLETE),
    ],
)
def test_whether_known_grams_count_when_something_else_is_missing(
    missing: dict[str, Any], of_known: State, of_all: State
) -> None:
    story = PlateStory(is_project=False)
    complete = FigureSet(id="typed", origin=Origin.TYPED, lines=(KNOWN,), duration_s=60)
    story.add(FiguresTyped(replace(complete, **missing)))
    verdict = story.verdict("typed")
    assert verdict.state is State.INCOMPLETE
    assert (verdict.state_of_known_grams, verdict.state_of_grams) == (of_known, of_all)

    # Old figures stay old, also when something is missing too.
    story.change(copies={"a": 2})
    expected = State.OLD if of_known is State.CURRENT else State.INCOMPLETE
    assert story.verdict("typed").state_of_known_grams is expected


# --- Place ----------------------------------------------------------------------------------------


def test_place_1_and_2_figures_that_do_not_count_stand_beside() -> None:
    story = PlateStory()
    story.project("a.3mf", saved=on(10), grams="20")
    story.sliced("old", facts(infill="25"), grams="21")
    story.sliced("waiting", notes(), grams="22")

    assert story.in_use == ("a.3mf", State.CURRENT)
    assert {story.place("old"), story.place("waiting")} == {Place.BESIDE}


def test_place_4_current_figures_come_back_from_the_history() -> None:
    story = PlateStory()
    story.project("a.3mf", facts(infill="15"), saved=on(10), grams="20")
    story.project("b.3mf", facts(infill="25"), saved=on(11), grams="21")
    assert story.place("a.3mf") is Place.HISTORY

    story.project("c.3mf", facts(infill="15"), saved=on(12))
    assert story.in_use == ("a.3mf", State.CURRENT)


def test_place_5_incomplete_figures_never_push_out_complete_ones() -> None:
    story = PlateStory()
    story.project("a.3mf", facts(infill="15"), saved=on(10), grams="20")
    story.project("b.3mf", facts(infill="25"), saved=on(11))
    unknown = replace(facts(infill="25"), content=None)
    story.sliced("unknown", unknown, grams=None)  # type: ignore[arg-type]

    assert story.in_use == ("a.3mf", State.OLD)
    assert (story.of("unknown"), story.place("unknown")) == (State.INCOMPLETE, Place.BESIDE)


def test_place_7_the_same_figures_are_no_second_set() -> None:
    story = PlateStory()
    story.project("a.3mf", saved=on(10))
    story.sliced("one", facts(), grams="20")
    story.sliced("again", facts(), grams="20.004")

    assert "again" not in story.state.sets
    assert story.state.sets["one"].more_files == ("again",)


def test_typed_figures_are_asked_about_and_the_new_current_ones_are_chosen() -> None:
    story = PlateStory()
    story.project("a.3mf", saved=on(10))
    story.typed()
    story.sliced("waiting.gcode", notes(), grams="21")
    assert (story.in_use[0], story.state.choices) == ("typed", ())

    story.sliced("s.gcode.3mf", facts(), grams="20")
    [choice] = story.state.choices
    assert (choice.reason, story.in_use[0]) == (ChoiceReason.TYPED_THERE, "s.gcode.3mf")

    story.choose("typed")
    assert (story.in_use[0], story.state.choices) == ("typed", ())


def test_a_gcode_with_two_filaments_does_not_push_out_better_figures() -> None:
    """Criterion 46: the .gcode leaves out the colour-change waste."""
    plate = two_filaments()
    pair = tuple(replace(one, settings={}) for one in plate.filaments or ())
    story = PlateStory()
    story.project("a.3mf", plate, saved=on(10))
    story.sliced("s.gcode.3mf", plate, two_colours=True, grams="15")
    gcode = PlateFacts(filaments=pair)
    story.sliced("p.gcode", gcode, two_colours=True, grams="14.10", ticked=True)

    assert story.state.sets["p.gcode"].figures.misses_waste
    [choice] = story.state.choices
    assert choice.reason is ChoiceReason.BETTER_THERE
    assert story.in_use == ("s.gcode.3mf", State.CURRENT)

    story.choose("p.gcode")
    assert story.in_use == ("p.gcode", State.CURRENT)


def test_a_last_print_only_counts_while_nothing_else_is_current() -> None:
    """Criterion 54."""
    story = PlateStory()
    story.project("a.3mf", facts(infill="15"), saved=on(10))
    print_of = FigureSet(
        id="print",
        origin=Origin.LAST_PRINT,
        made_for=story.state.now().facts,
        lines=lines("12.7"),
        duration_s=60,
    )
    story.sliced("s.gcode.3mf", facts(infill="15"), grams="13.10")
    story.add(LastPrintRecorded(print_of))
    assert story.in_use == ("s.gcode.3mf", State.CURRENT)

    without = PlateStory()
    without.project("a.3mf", facts(infill="15"), saved=on(10))
    without.add(LastPrintRecorded(print_of))
    assert without.in_use == ("print", State.CURRENT)

    without.sliced("s.gcode.3mf", facts(infill="15"), grams="13.10")
    assert without.in_use == ("s.gcode.3mf", State.CURRENT)

    without.shape("c", "square", "c.stl")
    without.use("c")
    assert without.of("print") is State.OLD


def test_typed_figures_only_ask_about_the_shape_of_an_stl() -> None:
    """E12: of a 3MF the settings weren't known then, so those couldn't be compared."""
    story = PlateStory(None)
    story.typed()
    story.shape("a1", "round", "round.stl")
    assert (story.of("typed"), story.state.asks_shape("typed")) == (State.COULDNT_COMPARE, True)

    story.shape_answer("typed", ShapeAnswer.YES)
    assert story.of("typed") is State.CURRENT

    with_project = PlateStory(None)
    with_project.typed()
    with_project.project("a.3mf", saved=on(10))
    assert with_project.of("typed") is State.COULDNT_COMPARE
    assert not with_project.state.asks_shape("typed")


# --- Events that fill in --------------------------------------------------------------------------


def test_the_first_colour_and_nozzle_set_here_are_filled_in() -> None:
    """E11: what was never known isn't changed."""
    story = PlateStory(is_project=False)
    figures = FigureSet(id="typed", origin=Origin.TYPED, lines=lines("9"), duration_s=60)
    story.add(FiguresTyped(figures))
    story.change(settings={"nozzle": "0.6"})
    assert story.in_use == ("typed", State.CURRENT)

    story.change(settings={"nozzle": "0.4"})
    assert story.in_use == ("typed", State.OLD)


def test_typed_figures_when_the_project_is_read_again() -> None:
    """E17: known on one side only."""
    story = PlateStory()
    story.project("a.3mf", facts(without=("infill",)), saved=on(10))
    story.typed()
    assert story.in_use == ("typed", State.CURRENT)

    story.add(FileReadAgain("a.3mf", replace(facts(), content="content of a.3mf")))
    assert story.in_use == ("typed", State.COULDNT_COMPARE)


def test_linking_an_object_later_changes_nothing() -> None:
    unlinked = thing(part=None, revision=None)
    story = PlateStory()
    story.events.clear()
    story.project("a.3mf", facts(replace(unlinked, name="a")), saved=on(10), grams="20")
    assert story.in_use == ("a.3mf", State.CURRENT)

    story.add(ContentsSet((PlateObject(part="a", revision="a1", name="a"),), on(11)))
    assert story.in_use == ("a.3mf", State.CURRENT)
    assert story.project_file == "a.3mf"


def test_an_accepted_shape_keeps_the_figures() -> None:
    """ "Revision b, sliced again" for a close shape."""
    story = PlateStory()
    story.project("a.3mf", saved=on(10), grams="20")
    close = thing("close")
    story.add(ShapeGiven("a1", "a", (close,), "close.3mf", on(11), is_accepted_beside=True))
    story.project("close.3mf", facts(close), saved=on(11))

    assert story.project_file == "close.3mf"
    assert story.in_use == ("a.3mf", State.CURRENT)


def test_another_unit_only_touches_figures_that_hold_a_shape() -> None:
    """E23."""
    story = PlateStory(is_project=False)
    story.typed()
    story.sliced("s.gcode.3mf", facts(), grams="20")
    story.add(UnitChanged("a1", (stl("round in inches"),)))

    assert story.of("typed") is State.CURRENT
    assert story.of("s.gcode.3mf") is State.OLD
