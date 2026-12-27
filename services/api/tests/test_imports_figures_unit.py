"""E23 of docs/design/D3.md: another unit for the STL that gave a revision its shape.

``small`` is that STL read as mm (1 x 0.5 x 0.5), ``large`` the same one read in inches.
"""

from dataclasses import replace

import pytest

from filamentry.imports.figures.events import ShapeGiven, UnitChanged
from filamentry.imports.figures.facts import PlateObject, ShapeAnswer
from filamentry.imports.figures.findings import ShapeReading
from filamentry.imports.figures.rows import Row
from filamentry.imports.figures.state import Reason, State
from filamentry.imports.figures.which_project import Gone
from tests.test_imports_figures_support import PlateStory, facts, notes, on, stl, thing

FILE = "first.stl"


def with_stl() -> PlateStory:
    return PlateStory("small", is_project=False)


def read_as(story: PlateStory, shape: str, *, is_unknown: bool = False) -> None:
    shapes = (replace(stl(shape), is_size_unknown=is_unknown),)
    story.add(UnitChanged("a1", shapes, FILE))


def large() -> PlateObject:
    return thing("large")


# --- Criterion 103 --------------------------------------------------------------------------------


def test_a_sliced_file_of_the_new_size_becomes_current_and_old_again() -> None:
    story = with_stl()
    story.sliced("s.gcode.3mf", facts(large()), grams="20")
    assert (story.of("s.gcode.3mf"), story.rows("s.gcode.3mf")) == (State.OLD, ["shape"])

    read_as(story, "large")
    assert story.in_use == ("s.gcode.3mf", State.CURRENT)

    read_as(story, "small")
    assert (story.of("s.gcode.3mf"), story.rows("s.gcode.3mf")) == (State.OLD, ["shape"])


def test_an_unknown_unit_is_compared_as_mm() -> None:
    story = with_stl()
    story.sliced("large.gcode.3mf", facts(large()), grams="20")
    story.sliced("small.gcode.3mf", facts(thing("small")), grams="21")
    read_as(story, "large")
    read_as(story, "small", is_unknown=True)

    verdict = story.verdict("large.gcode.3mf")
    assert (verdict.state, verdict.reason) == (State.COULDNT_COMPARE, Reason.SIZE_UNKNOWN)
    assert (verdict.shape, verdict.differences) == (ShapeReading.SIZE_UNKNOWN, ())
    assert story.of("small.gcode.3mf") is State.CURRENT

    # Known again: the same size as a moment ago, so now it is said that the shape differs.
    read_as(story, "small")
    assert story.of("large.gcode.3mf") is State.OLD


def test_with_an_unknown_unit_another_difference_still_makes_figures_old() -> None:
    story = PlateStory("small", is_project=False)
    story.project("p.3mf", facts(thing("small")), saved=on(10))
    story.sliced("s.gcode.3mf", facts(large(), infill="25"), grams="20")
    read_as(story, "small", is_unknown=True)

    verdict = story.verdict("s.gcode.3mf")
    assert verdict.state is State.OLD
    assert [one.row for one in verdict.differences] == [Row.INFILL]


# --- Criterion 104 --------------------------------------------------------------------------------


def test_the_project_of_the_old_size_goes_and_comes_back() -> None:
    story = with_stl()
    story.project("small.3mf", facts(thing("small")), saved=on(10), grams="20")
    assert (story.project_file, story.in_use) == ("small.3mf", ("small.3mf", State.CURRENT))

    read_as(story, "large")
    assert story.project_file is None
    assert (story.of("small.3mf"), story.rows("small.3mf")) == (State.OLD, ["shape"])

    read_as(story, "small")
    assert (story.project_file, story.in_use) == ("small.3mf", ("small.3mf", State.CURRENT))


def test_a_listed_3mf_of_the_new_size_becomes_the_project() -> None:
    story = with_stl()
    story.project("small.3mf", facts(thing("small")), saved=on(10), grams="20")
    story.project("large.3mf", facts(large()), saved=on(11), grams="300")
    assert story.project_file == "small.3mf"

    read_as(story, "large")
    assert (story.project_file, story.in_use) == ("large.3mf", ("large.3mf", State.CURRENT))

    read_as(story, "small")
    assert (story.project_file, story.in_use) == ("small.3mf", ("small.3mf", State.CURRENT))


def test_the_table_decides_between_several_and_a_file_that_lost_stays_lost() -> None:
    story = with_stl()
    story.project("newer.3mf", facts(large(), infill="25"), saved=on(12))
    story.project("older.3mf", facts(large()), saved=on(11))
    read_as(story, "large")
    assert (story.project_file, story.asks_about) == ("newer.3mf", [])

    read_as(story, "small")
    assert story.project_file is None

    story.gone("newer.3mf", Gone.DELETED)
    read_as(story, "large")
    assert story.project_file == "newer.3mf"


def test_a_newer_project_of_the_old_size_stays_after_the_undo() -> None:
    story = with_stl()
    story.project("small.3mf", facts(thing("small")), saved=on(10))
    read_as(story, "large")
    story.project("newer.3mf", facts(thing("small"), infill="25"), saved=on(20))
    assert story.project_file is None

    read_as(story, "small")
    assert story.project_file == "newer.3mf"


def test_what_was_set_here_stays_when_a_waiting_file_becomes_the_project() -> None:
    story = with_stl()
    story.project("large.3mf", facts(large()), saved=on(10))
    story.change(settings={"nozzle": "0.6"}, copies={"a": 3})
    read_as(story, "large")

    assert story.project_file == "large.3mf"
    assert story.state.settings_here == {"nozzle": "0.6"}
    assert [one.copies for one in story.state.contents] == [3]


def test_a_file_that_is_gone_no_longer_waits() -> None:
    story = with_stl()
    story.project("large.3mf", facts(large()), saved=on(10))
    story.gone("large.3mf", Gone.DELETED)
    read_as(story, "large")

    assert story.project_file is None


# --- Figures that aren't about the unit -----------------------------------------------------------


@pytest.mark.parametrize("has_large_project", [False, True])
def test_typed_figures_keep_their_state_also_when_the_project_changes(
    has_large_project: bool,
) -> None:
    story = with_stl()
    story.project("small.3mf", facts(thing("small")), saved=on(10))
    story.typed("before")
    story.change(copies={"a": 2})
    story.typed("typed")

    if has_large_project:
        story.project("large.3mf", facts(large(), infill="25"), saved=on(11))

    expected = (State.CURRENT, State.OLD)

    for shape, is_unknown in (("large", False), ("metres", False), ("small", True)):
        read_as(story, shape, is_unknown=is_unknown)
        assert (story.of("typed"), story.of("before")) == expected, shape
        assert story.rows("before") == ["copies"]

    # What the owner changes afterwards does count.
    read_as(story, "large")
    story.change(day=21, copies={"a": 5})
    assert story.of("typed") is State.OLD


def test_a_new_project_after_the_unit_counts_for_typed_figures_too() -> None:
    story = with_stl()
    story.project("small.3mf", facts(thing("small")), saved=on(10))
    story.typed()
    read_as(story, "large")
    assert story.of("typed") is State.CURRENT

    story.project("large.3mf", facts(large(), infill="25"), saved=on(20))
    assert (story.of("typed"), story.rows("typed")) == (State.OLD, ["infill"])


def test_figures_typed_after_the_unit_keep_their_state_when_it_is_undone() -> None:
    story = with_stl()
    story.project("small.3mf", facts(thing("small"), infill="25"), saved=on(10))
    read_as(story, "large")
    story.typed()
    assert story.of("typed") is State.CURRENT

    read_as(story, "small")
    assert (story.project_file, story.of("typed")) == ("small.3mf", State.CURRENT)


def test_a_ticked_gcode_stays_confirmed() -> None:
    """E7: this never makes it "Not confirmed"."""
    story = with_stl()
    story.project("small.3mf", facts(thing("small")), saved=on(10))
    story.sliced("s.gcode", notes(), grams="20", ticked=True)
    story.sliced("waits.gcode", notes(), grams="21", sliced=on(12))
    states = (story.of("s.gcode"), story.of("waits.gcode"))
    assert states == (State.CURRENT, State.NOT_CONFIRMED)

    for shape in ("large", "small"):
        read_as(story, shape)
        assert (story.of("s.gcode"), story.of("waits.gcode")) == states

    # A tick after the unit is about the plate that it is compared with.
    read_as(story, "large")
    story.tick("waits.gcode")
    assert story.of("waits.gcode") is State.CURRENT


def test_the_answer_about_the_shape_isnt_asked_again() -> None:
    story = PlateStory(None)
    story.sliced("s.gcode", notes(), grams="20", ticked=True)
    story.shape("a1", "small", FILE)
    assert story.state.asks_shape("s.gcode")
    story.shape_answer("s.gcode", ShapeAnswer.NO)
    assert story.of("s.gcode") is State.OLD

    read_as(story, "large")
    assert story.of("s.gcode") is State.OLD
    assert not story.state.asks_shape("s.gcode")


# --- Only the file that gave the shape ------------------------------------------------------------


def test_the_unit_of_a_file_that_didnt_give_the_shape_changes_nothing() -> None:
    story = PlateStory(None)
    story.project("small.3mf", facts(thing("small")), saved=on(10), grams="20")
    story.shape("a1", "small", FILE, day=11)
    read_as(story, "large")

    assert (story.project_file, story.in_use) == ("small.3mf", ("small.3mf", State.CURRENT))


def test_a_file_with_a_unit_keeps_the_size_that_it_had() -> None:
    """Once the STL is gone, the revision has the size of the 3MF again."""
    story = with_stl()
    story.project("small.3mf", facts(thing("small")), saved=on(10), grams="20")
    story.shape("a1", "small", "small.3mf", dated=True)
    read_as(story, "large")
    assert story.in_use == ("small.3mf", State.OLD)

    story.gone(FILE, Gone.DELETED)
    assert (story.project_file, story.in_use) == ("small.3mf", ("small.3mf", State.CURRENT))


def test_a_shape_accepted_in_one_size_isnt_accepted_in_another() -> None:
    """ "Revision b, sliced again" for a close shape."""
    story = with_stl()
    story.add(ShapeGiven("a1", "a", (thing("close"),), "close", on(3), is_accepted_beside=True))
    story.sliced("s.gcode.3mf", facts(thing("close")), grams="20")
    assert story.of("s.gcode.3mf") is State.CURRENT

    read_as(story, "large")
    assert story.of("s.gcode.3mf") is State.OLD
    read_as(story, "small")
    assert story.of("s.gcode.3mf") is State.CURRENT


def test_the_same_unit_again_changes_nothing() -> None:
    story = with_stl()
    story.project("small.3mf", facts(thing("small")), saved=on(10), grams="20")
    read_as(story, "large")
    once = story.state
    read_as(story, "large")

    assert story.state == once
