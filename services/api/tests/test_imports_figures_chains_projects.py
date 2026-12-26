"""The chains of events 81 to 90 of docs/design/D3.md, on the rule alone."""

from dataclasses import replace

from filamentry.imports.figures.by_date import DateOutcome
from filamentry.imports.figures.events import FileReadAgain
from filamentry.imports.figures.facts import PlateObject
from filamentry.imports.figures.place import ChoiceReason, Place
from filamentry.imports.figures.rows import Row
from filamentry.imports.figures.state import Reason, State
from tests.test_imports_figures_support import (
    PlateStory,
    black,
    facts,
    notes,
    on,
    thing,
)

CURRENT = State.CURRENT
OLD = State.OLD
NOT_CONFIRMED = State.NOT_CONFIRMED
COULDNT_COMPARE = State.COULDNT_COMPARE


def with_project(plate=None, saved=None, **details) -> PlateStory:  # type: ignore[no-untyped-def]
    story = PlateStory()
    story.project("a.3mf", plate, saved=saved, **details)

    return story


def outcome(story: PlateStory, name: str) -> DateOutcome | None:
    by_date = story.verdict(name).by_date

    return by_date.outcome if by_date else None


def _speeds(material: str, colour: str = "Black"):  # type: ignore[no-untyped-def]
    other = replace(black(material, colour), settings={"flow": "0.98", "volume_speed": "21"})

    return facts(filament=other, speed_outer_wall="200", speed_infill="250")


def test_chain_81_figures_for_another_material() -> None:
    story = with_project(saved=on(10), grams="13.10")
    story.project("pla.3mf", _speeds("PLA"), grams="14.10", whole=False)

    assert story.in_use == ("a.3mf", CURRENT)
    assert story.project_file == "a.3mf"
    assert not story.asks_about
    assert (story.of("pla.3mf"), story.place("pla.3mf")) == (CURRENT, Place.IN_USE)
    assert story.verdict("pla.3mf").not_compared == (Row.SPEEDS, Row.FLOW, Row.VOLUME_SPEED)

    # The plate itself gets the other material, and goes back.
    story.colour("Black", "PLA")
    assert story.in_use == ("pla.3mf", CURRENT)
    assert (story.of("a.3mf"), story.place("a.3mf")) == (OLD, Place.HISTORY)

    story.colour("Black", "PETG", day=21)
    assert story.in_use == ("a.3mf", CURRENT)


def test_chain_81_other_infill_and_another_colour_of_the_same_material() -> None:
    story = with_project(saved=on(10), grams="13.10")
    other_infill = replace(_speeds("PLA"), settings={**_speeds("PLA").settings, "infill": "40"})
    story.project("pla.3mf", other_infill, grams="14.10", whole=False)
    story.project("white.3mf", _speeds("PETG", "White"), grams="13.2", whole=False)

    assert story.rows("pla.3mf") == ["infill"]
    assert story.of("white.3mf") is OLD
    assert story.in_use == ("a.3mf", CURRENT)


def test_chain_82_a_changed_project_with_an_older_sliced_file() -> None:
    story = with_project(facts(infill="25"), drop="d")
    story.sliced("s.gcode.3mf", facts(infill="15"), drop="d")
    assert story.in_use == ("s.gcode.3mf", OLD)
    assert not story.asks_about

    # Another plate of the same project, on which nothing changed.
    story = with_project(facts(infill="15"), drop="d")
    story.sliced("s.gcode.3mf", facts(infill="15"), drop="d")
    assert story.in_use == ("s.gcode.3mf", CURRENT)


def test_chain_82_the_project_is_here_already() -> None:
    story = with_project(facts(infill="15"))
    story.project("b.3mf", facts(infill="25"), drop="d")
    story.sliced("s.gcode.3mf", facts(infill="15"), drop="d")
    assert story.asks_about == ["b.3mf"]
    assert story.of("s.gcode.3mf") is CURRENT

    story.answer("b.3mf", new=True)
    assert story.of("s.gcode.3mf") is OLD


def test_chain_83_two_files_of_the_same_day() -> None:
    def asked() -> PlateStory:
        story = with_project(facts(infill="25"), saved=on(15, None), grams="20")
        story.project("b.3mf", facts(infill="15"), saved=on(15, None), grams="13")
        assert story.asks_about == ["b.3mf"]
        assert (story.of("b.3mf"), story.place("b.3mf")) == (COULDNT_COMPARE, Place.BESIDE)
        assert story.verdict("b.3mf").reason is Reason.PROJECT_QUESTION

        return story

    here = asked()
    here.answer("b.3mf", new=False)
    assert here.rows("b.3mf") == ["infill"]
    assert here.in_use == ("a.3mf", CURRENT)

    new = asked()
    answered = new.answer("b.3mf", new=True)
    assert new.in_use == ("b.3mf", CURRENT)
    assert new.of("a.3mf") is OLD

    new.undo(answered)
    assert new.asks_about == ["b.3mf"]
    assert new.in_use == ("a.3mf", CURRENT)


def test_chain_84_three_projects_never_go_round_in_a_circle() -> None:
    a, b, c = (facts(infill=share) for share in ("15", "25", "35"))

    story = with_project(a, saved=on(15))
    story.project("b.3mf", b)
    story.answer("b.3mf", new=False)
    story.project("c.3mf", c, saved=on(9))
    assert (story.project_file, story.asks_about) == ("a.3mf", [])

    story = with_project(a, saved=on(15))
    story.project("b.3mf", b)
    story.project("c.3mf", c, saved=on(9))
    assert story.asks_about == ["b.3mf"]
    story.answer("b.3mf", new=True)
    assert (story.project_file, story.asks_about) == ("b.3mf", [])

    story = with_project(a, saved=on(15))
    story.project("b.3mf", b)
    story.answer("b.3mf", new=True)
    story.project("c.3mf", c, saved=on(9))
    assert (story.project_file, story.asks_about) == ("b.3mf", ["c.3mf"])


def test_chain_85_one_drop_with_and_without_figures() -> None:
    for first in ("plain.3mf", "sliced.3mf"):
        story = PlateStory()
        plates = {"plain.3mf": (facts(infill="25"), None), "sliced.3mf": (facts(infill="15"), "9")}

        for name in sorted(plates, key=lambda one: one != first):
            plate, grams = plates[name]
            story.project(name, plate, grams=grams, drop="d")

        assert (story.project_file, story.asks_about) == ("plain.3mf", [])
        assert story.in_use == ("sliced.3mf", OLD)

    story = PlateStory()
    story.project("one.3mf", facts(infill="25"), grams="8", drop="d")
    story.project("two.3mf", facts(infill="15"), grams="9", drop="d")
    assert story.asks_about == ["two.3mf"]


def _too_detailed(file: str) -> PlateObject:
    return thing(None, unread_in=file)


def test_chain_86_shapes_that_were_not_read() -> None:
    story = with_project(facts(_too_detailed("a.3mf")), saved=on(10), grams="212.40")
    assert story.in_use == ("a.3mf", CURRENT)

    story.project("b.3mf", facts(_too_detailed("b.3mf")), saved=on(11), gives_shape=False)
    assert story.in_use == ("a.3mf", COULDNT_COMPARE)
    assert story.verdict("a.3mf").reason is Reason.SHAPE_NOT_READ

    story.project("a.3mf again", facts(_too_detailed("a.3mf")), saved=on(12), gives_shape=False)
    assert story.in_use == ("a.3mf", CURRENT)


def test_chain_86_a_ticked_gcode_and_typed_figures() -> None:
    story = with_project(facts(_too_detailed("a.3mf")), saved=on(10))
    story.sliced("p.gcode", notes(), sliced=on(11), ticked=True)
    story.project("b.3mf", facts(_too_detailed("b.3mf")), saved=on(12), gives_shape=False)
    assert story.of("p.gcode") is NOT_CONFIRMED

    without_shape = PlateStory(None)
    without_shape.typed()
    assert without_shape.in_use == ("typed", CURRENT)


def test_chain_87_copies_set_in_the_app_after_the_slicing() -> None:
    story = with_project(facts(thing(copies=2)), saved=on(12))
    story.change(day=20, copies={"a": 3})
    story.sliced("p.gcode", notes(), sliced=on(9))
    story.sliced("undated.gcode", notes(), grams="21")
    assert (story.of("p.gcode"), outcome(story, "p.gcode")) == (
        OLD,
        DateOutcome.CHANGED_HERE_AFTER,
    )
    assert story.of("undated.gcode") is NOT_CONFIRMED

    story.change(day=21, copies={"a": 2})
    assert (story.of("p.gcode"), outcome(story, "p.gcode")) == (
        NOT_CONFIRMED,
        DateOutcome.PROJECT_SAVED_AFTER,
    )
    assert story.of("undated.gcode") is NOT_CONFIRMED


def test_chain_88_reading_again_finds_the_infill() -> None:
    silent = facts(without=("infill",))

    def after_project() -> PlateStory:
        story = with_project(silent, saved=on(10))
        story.sliced("p.gcode", notes(), sliced=on(11), ticked=True)
        assert story.of("p.gcode") is CURRENT

        story.add(FileReadAgain("a.3mf", facts(infill="25")))
        assert story.of("p.gcode") is NOT_CONFIRMED

        return story

    same = after_project()
    same.add(FileReadAgain("p.gcode", notes(infill="25")))
    assert same.of("p.gcode") is CURRENT

    other = after_project()
    other.add(FileReadAgain("p.gcode", notes(infill="15")))
    assert other.of("p.gcode") is OLD


def test_reading_again_finds_a_value_only_in_the_gcode() -> None:
    """E17: known on one side only, so the tick is asked again."""
    story = with_project(facts(without=("infill",)), saved=on(10))
    story.sliced("p.gcode", notes(), sliced=on(11), ticked=True)
    story.add(FileReadAgain("p.gcode", notes(infill="25")))

    assert story.of("p.gcode") is NOT_CONFIRMED


def test_chain_89_the_whole_project_takes_back_a_colour_set_here() -> None:
    story = with_project(saved=on(10), grams="133.14")
    story.colour("White")
    story.sliced("s.gcode.3mf", facts(), grams="134")
    assert story.in_use == ("a.3mf", OLD)
    assert (story.of("s.gcode.3mf"), story.place("s.gcode.3mf")) == (OLD, Place.BESIDE)

    story.project("b.3mf", saved=on(21))
    assert story.in_use == ("a.3mf", CURRENT)
    assert (story.of("s.gcode.3mf"), story.place("s.gcode.3mf")) == (CURRENT, Place.BESIDE)
    assert [one.row for one in story.state.replaced] == [Row.COLOUR]


def test_chain_90_two_sliced_files_without_a_project() -> None:
    story = PlateStory(is_project=False)
    story.sliced("s15.gcode.3mf", facts(infill="15"), grams="15")
    assert story.in_use == ("s15.gcode.3mf", CURRENT)

    story.sliced("s25.gcode.3mf", facts(infill="25"), grams="25")
    [choice] = story.state.choices
    assert choice.reason is ChoiceReason.ANOTHER_SLICE_THERE
    assert story.in_use == ("s15.gcode.3mf", CURRENT)

    story.project("a.3mf", facts(infill="25"), saved=on(12))
    assert story.of("s15.gcode.3mf") is OLD
    assert story.in_use == ("s25.gcode.3mf", CURRENT)
    assert not story.state.choices


def test_chain_90_the_project_names_a_setting_that_the_sliced_file_does_not() -> None:
    story = PlateStory(is_project=False)
    story.sliced("s.gcode.3mf", facts(without=("ironing",)))
    story.project("a.3mf", saved=on(12))

    assert story.in_use == ("s.gcode.3mf", COULDNT_COMPARE)
    assert story.verdict("s.gcode.3mf").not_checked == (Row.IRONING,)
