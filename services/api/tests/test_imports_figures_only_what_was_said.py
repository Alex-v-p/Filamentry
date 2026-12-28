"""An answer or a file fills in only what it says, and what nobody knows is never the same.

On the rule alone, with hand-made facts.
"""

from dataclasses import replace
from decimal import Decimal

import pytest

from filamentry.imports.figures.compare import compare
from filamentry.imports.figures.events import (
    ContentsSet,
    FiguresCompleted,
    FiguresTyped,
    LastPrintRecorded,
    ShapeGiven,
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
from filamentry.imports.figures.fill_in import with_shape_of
from filamentry.imports.figures.left_out import filaments_left_out
from filamentry.imports.figures.place import Place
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

CURRENT = State.CURRENT
OLD = State.OLD
NOT_CONFIRMED = State.NOT_CONFIRMED
COULDNT_COMPARE = State.COULDNT_COMPARE

UNNAMED = replace(black(), colour=None)
WHITE = PlateFilament("PETG", "White", 2)


# --- A named colour, and one of two totals --------------------------------------------------------


def two_files_without_a_colour() -> PlateStory:
    story = PlateStory()
    story.project("a.3mf", saved=on(10))
    story.sliced("one", facts(filament=UNNAMED), grams="20")
    story.sliced("two", facts(filament=UNNAMED), grams="21")
    assert (story.of("one"), story.of("two")) == (COULDNT_COMPARE, COULDNT_COMPARE)

    return story


def test_a_named_colour_is_that_of_one_file() -> None:
    story = two_files_without_a_colour()
    story.add(FiguresCompleted("one", lines("20", black()), None, 3600))
    assert (story.of("one"), story.of("two")) == (CURRENT, COULDNT_COMPARE)

    story = two_files_without_a_colour()
    story.add(FiguresCompleted("one", lines("20", black(colour="White")), None, 3600))
    assert (story.of("one"), story.of("two")) == (OLD, COULDNT_COMPARE)


def test_a_named_colour_is_filled_in_on_a_plate_that_did_not_know_it() -> None:
    story = PlateStory()
    story.project("a.3mf", facts(filament=UNNAMED), saved=on(10))
    story.sliced("one", facts(filament=UNNAMED))
    assert story.of("one") is CURRENT

    story.add(FiguresCompleted("one", lines("20", black()), None, 3600))
    assert story.of("one") is CURRENT


def test_picking_a_total_names_nothing() -> None:
    """The lines of the file can have a colour that its settings for the plate don't name."""
    story = PlateStory()
    story.project("a.3mf", facts(filament=UNNAMED), saved=on(10))
    known = FigureSet(id="x", origin=Origin.TYPED, lines=lines("20"), duration_s=60)
    story.add(FiguresTyped(known))
    before = story.state
    story.add(FiguresCompleted("x", lines("21"), None, 60))

    assert story.state.projects == before.projects
    assert story.state.sets["x"].figures.made_for == before.sets["x"].figures.made_for


# --- Filaments that nobody is sure of -------------------------------------------------------------


def painted(*filaments: PlateFilament) -> PlateFacts:
    """A project that isn't sliced: only the slot of its object is surely used."""
    return replace(facts(), filaments=(black(), *filaments))


def test_another_colour_in_a_slot_that_may_be_used_is_not_the_same() -> None:
    white = painted(replace(WHITE, is_used=False))
    red = painted(replace(WHITE, colour="Red", is_used=False))
    found = compare(red, white)

    assert not found.is_same
    assert found.missing_on_one_side == (Row.COLOUR,)
    assert compare(white, white).is_same


def test_typed_grams_say_that_the_filament_is_used() -> None:
    story = PlateStory()
    story.project("a.3mf", painted(replace(WHITE, is_used=False)), saved=on(10))
    both = (Line(1, Decimal(15), "PETG", "Black"), Line(2, Decimal(5), "PETG", "White"))
    story.add(FiguresTyped(FigureSet("typed", Origin.TYPED, lines=both, duration_s=60)))
    assert story.of("typed") is CURRENT

    red = painted(replace(WHITE, colour="Red", is_used=False))
    story.project("b.3mf", red, saved=on(11))
    assert story.of("typed") is OLD
    assert story.rows("typed") == ["colour"]


def test_which_filaments_have_no_line() -> None:
    plate = (black(), WHITE)

    def left_out(*given: Line) -> list[str | None]:
        return [one.colour for one in filaments_left_out(plate, given)]

    assert left_out() == ["Black", "White"]
    assert left_out(Line(1, Decimal(1), "PETG", "Black")) == ["White"]
    assert left_out(Line(2)) == ["Black"]
    # The names go before the slot.
    assert left_out(Line(1, Decimal(1), "PETG", "White")) == ["Black"]
    assert left_out(Line(1), Line(2, not_used=True)) == []
    assert filaments_left_out((black(), replace(WHITE, is_used=False)), ()) == []


# --- What was on the plate ------------------------------------------------------------------------


def test_a_tick_stays_when_the_contents_are_entered_later() -> None:
    story = PlateStory(None)
    story.events.clear()
    story.sliced("p.gcode", notes(), ticked=True)
    assert story.of("p.gcode") is CURRENT

    story.add(ContentsSet((PlateObject(part="a", revision="a1"),), on(12), is_entered=True))
    assert story.of("p.gcode") is CURRENT


def test_a_shape_that_comes_with_the_contents_is_still_asked() -> None:
    """Chain 69, for a plate of which nobody knew what it prints."""
    story = PlateStory(None)
    story.events.clear()
    story.sliced("s.gcode.3mf", notes(), ticked=True)
    story.shape("a1", "round", "round.stl")
    story.add(ContentsSet((PlateObject(part="a", revision="a1"),), on(12)))
    assert story.state.asks_shape("s.gcode.3mf")
    assert story.of("s.gcode.3mf") is NOT_CONFIRMED

    story.shape_answer("s.gcode.3mf", ShapeAnswer.YES)
    assert story.of("s.gcode.3mf") is CURRENT


def test_a_print_of_an_unknown_plate_stays_unknown() -> None:
    story = PlateStory(None)
    story.events.clear()
    figures = FigureSet(
        "print", Origin.LAST_PRINT, lines=lines("9"), duration_s=60, is_plate_known=False
    )
    story.add(LastPrintRecorded(figures))
    story.shape("a1", "round", "round.stl")
    story.add(ContentsSet((PlateObject(part="a", revision="a1"),), on(12), is_entered=True))

    assert story.of("print") is COULDNT_COMPARE


def test_replaying_a_short_print_leaves_the_previous_figures_in_place() -> None:
    story = PlateStory()
    figures = FigureSet("print", Origin.LAST_PRINT, lines=lines("9"), duration_s=60)
    story.add(LastPrintRecorded(figures))
    story.add(LastPrintRecorded(replace(figures, id="short", duration_s=2)))

    assert "print" in story.state.sets
    assert "short" not in story.state.sets


def test_a_material_set_for_the_first_time_is_not_that_of_figures_for_another() -> None:
    story = PlateStory(is_project=False)
    story.typed()
    story.colour("Black")
    assert story.of("typed") is CURRENT

    story = PlateStory(is_project=False)
    story.typed()
    story.colour("White", "PLA")
    assert story.of("typed") is not CURRENT


# --- Copies set here, when what is on the plate is read again -------------------------------------


def two_parts(*copies: int, second_part: str = "b") -> ContentsSet:
    first, second = (
        PlateObject((Placement(number),), part=part, revision=revision)
        for number, part, revision in zip(copies, ("a", second_part), ("a1", "b1"), strict=True)
    )

    return ContentsSet((first, second), on(2))


def copies_in(story: PlateStory) -> dict[str | None, int]:
    return {one.revision: one.copies for one in story.state.contents}


def test_copies_set_here_stay_when_the_contents_are_read_from_the_file_again() -> None:
    story = PlateStory(None)
    story.add(two_parts(1, 3))
    story.change(copies={"a": 2})
    story.add(two_parts(1, 3))

    assert copies_in(story) == {"a1": 2, "b1": 3}


def test_copies_of_merged_parts_add_up_once() -> None:
    story = PlateStory(None)
    story.add(two_parts(1, 3))
    story.change(copies={"a": 2})
    story.add(two_parts(2, 3, second_part="a"))
    story.use("a1")
    assert copies_in(story) == {"a1": 5}

    # The file still counts its own objects.
    story.add(two_parts(1, 3, second_part="a"))
    story.use("a1")
    assert copies_in(story) == {"a1": 5}
    assert [one.copies for one in story.state.now().facts.objects or ()] == [5]


def test_copies_set_here_go_along_to_a_part_that_is_split_off() -> None:
    story = PlateStory(None)
    story.change(copies={"a": 2})
    story.add(ContentsSet((PlateObject((Placement(2),), part="c", revision="a1"),), on(3)))

    assert dict(story.state.changes.copies) == {"c": 2}


# --- "Yes" for a revision with several shapes -----------------------------------------------------


def shape_with_two_objects(story: PlateStory) -> None:
    story.add(ShapeGiven("a1", "a", (stl("round"), stl("square")), "two.stl", on(10)))


@pytest.mark.parametrize(("copies_now", "expected"), [(2, CURRENT), (1, OLD), (4, OLD)])
def test_yes_about_two_shapes_hides_no_change_of_copies(copies_now: int, expected: State) -> None:
    def contents(copies: int) -> ContentsSet:
        entry = PlateObject((Placement(copies),), part="a", revision="a1")

        return ContentsSet((entry,), on(2), is_change=True, is_entered=True)

    story = PlateStory(None)
    story.add(contents(2))
    story.typed()
    story.add(contents(copies_now))
    shape_with_two_objects(story)
    story.shape_answer("typed", ShapeAnswer.YES)
    assert story.of("typed") is expected

    story.add(contents(2))
    assert story.of("typed") is CURRENT


@pytest.mark.parametrize(
    ("copies_then", "copies_now", "expected"),
    # The file counts each object apart, and the contents of the plate count them together.
    [(2, (1, 1), CURRENT), (2, (2, 2), OLD), (1, (1, 1), OLD), (4, (2, 2), CURRENT)],
)
def test_yes_about_two_objects_of_a_project_hides_no_change_of_copies(
    copies_then: int, copies_now: tuple[int, int], expected: State
) -> None:
    now = tuple(
        thing(shape, copies=copies)
        for shape, copies in zip(("round", "square"), copies_now, strict=True)
    )
    known = PlateObject((Placement(copies_then),), part="a", revision="a1")
    filled = with_shape_of(PlateFacts(objects=now))(PlateFacts(objects=(known,)))
    has_other_copies = any(
        one.row in (Row.COPIES, Row.SHAPE)
        for one in compare(PlateFacts(objects=now), filled).differences
    )

    assert has_other_copies is (expected is OLD)


# --- The same figures again (place nr. 7) ---------------------------------------------------------


def test_the_same_figures_with_the_tick_count() -> None:
    story = PlateStory()
    story.project("a.3mf", saved=on(10))
    story.sliced("first", notes(), sliced=on(11))
    story.sliced("again", notes(), sliced=on(11), ticked=True)

    assert story.in_use == ("again", CURRENT)


def test_the_same_figures_from_a_newer_slice_are_not_old_by_date() -> None:
    story = PlateStory()
    story.project("a.3mf", facts(walls="2"), saved=on(5))
    story.project("b.3mf", facts(), saved=on(10))
    story.change(day=12, copies={"a": 2})
    story.sliced("before", notes(), sliced=on(9))
    assert story.in_use == ("before", OLD)

    story.sliced("after", notes(), sliced=on(13))
    assert story.in_use == ("after", NOT_CONFIRMED)

    # The same file once more brings nothing new.
    story.sliced("copy", notes(), sliced=on(13))
    assert "copy" not in story.state.sets
    assert story.place("before") is Place.HISTORY


# --- Objects that a file leaves out ---------------------------------------------------------------


def test_two_files_that_leave_out_their_objects_are_not_the_same() -> None:
    silent = replace(facts(), objects=None, leaves_objects_out=True)
    story = PlateStory(None)
    story.events.clear()
    story.project("a.3mf", silent, saved=on(10), grams="20")
    assert story.in_use == ("a.3mf", CURRENT)
    story.typed()
    assert story.of("typed") is CURRENT

    story.project("b.3mf", silent, saved=on(11))
    assert story.of("a.3mf") is COULDNT_COMPARE
    # Typed figures on a plate that has no shape at all stay as they are.
    assert story.of("typed") is CURRENT


def test_an_stl_shape_fills_in_no_paint() -> None:
    story = PlateStory(None)
    story.typed()
    story.add(ContentsSet((PlateObject(part="a", revision="a1"),), on(2)))
    story.shape("a1", "round", "round.stl", entry=stl())
    story.shape_answer("typed", ShapeAnswer.YES)
    [filled] = story.state.sets["typed"].figures.made_for.objects or ()

    assert (filled.shape, filled.painted_supports, filled.copies) == ("round", None, 1)
    assert story.of("typed") is CURRENT
