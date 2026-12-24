"""The chains of events 61 to 90 of docs/design/D3.md, on the rule alone.

The renamed setting of chain 72 and chain 102 are about the reader; those tests are in
``test_imports_parsing_plate_settings.py``.
"""

from dataclasses import replace

from filamentry.imports.figures.by_date import DateOutcome
from filamentry.imports.figures.events import FileReadAgain
from filamentry.imports.figures.facts import PlateObject, ShapeAnswer
from filamentry.imports.figures.place import ChoiceReason, Place
from filamentry.imports.figures.rows import Row
from filamentry.imports.figures.state import Reason, State
from filamentry.imports.figures.which_project import Gone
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


# --- 61 to 70 -------------------------------------------------------------------------------------


def test_chain_61_a_ticked_gcode_through_a_new_revision_and_back() -> None:
    for dated in (True, False):
        story = with_project(saved=on(10) if dated else None)
        story.sliced("p.gcode", notes(), sliced=on(11), ticked=True)
        assert story.in_use == ("p.gcode", CURRENT)

        story.project("a2.3mf", saved=on(12) if dated else None)
        assert not story.asks_about
        assert story.in_use == ("p.gcode", CURRENT)

        story.shape("a2", "square", "two.stl", day=13)
        assert story.in_use == ("p.gcode", CURRENT)

        story.use("a2", day=14)
        assert story.in_use == ("p.gcode", OLD)

        story.use("a1", day=15)
        assert story.in_use == ("p.gcode", CURRENT)


def test_chain_61_the_project_of_revision_1_was_saved_with_other_walls_meanwhile() -> None:
    story = with_project(saved=on(10))
    story.sliced("p.gcode", notes(), sliced=on(11), ticked=True)
    story.shape("a2", "square", "two.stl", day=13)
    story.use("a2", day=14)
    story.project("a2.3mf", facts(walls="4"), saved=on(15), again=False)
    story.use("a1", day=16)

    assert story.in_use == ("p.gcode", OLD)
    assert story.rows("p.gcode") == ["walls"]


def test_chain_61_a_gcode_without_a_tick_is_old_as_well() -> None:
    story = with_project(saved=on(10))
    story.sliced("p.gcode", notes())
    story.shape("a2", "square", "two.stl", day=13)
    story.use("a2", day=14)

    assert story.in_use == ("p.gcode", OLD)
    assert story.verdict("p.gcode").reason is Reason.REVISION_BEFORE


def test_chain_62_a_sliced_file_with_shape_follows_the_infill_of_the_project() -> None:
    story = with_project(facts(infill="15"), saved=on(10))
    story.sliced("s.gcode.3mf", facts(infill="15"))
    assert story.in_use == ("s.gcode.3mf", CURRENT)

    story.project("a2.3mf", facts(infill="25"), saved=on(11))
    assert story.in_use == ("s.gcode.3mf", OLD)

    story.project("a3.3mf", facts(infill="15"), saved=on(12))
    assert story.in_use == ("s.gcode.3mf", CURRENT)


def test_chain_63_a_plate_with_two_parts() -> None:
    hood = thing("hood 1", "h1", "hood")
    grille = thing("grille 1", "g1", "grille")
    story = PlateStory()
    story.project("nas.3mf", facts(hood, grille), saved=on(10), grams="135.23")
    assert story.in_use == ("nas.3mf", CURRENT)

    story.shape("h2", "hood 2", "hood-2.stl", part="hood")
    story.shape("g2", "grille 2", "grille-2.stl", part="grille")

    for revision, part, expected in (
        ("h2", "hood", OLD),
        ("g2", "grille", OLD),
        ("h1", "hood", OLD),
        ("g1", "grille", CURRENT),
    ):
        story.use(revision, part)
        assert story.in_use == ("nas.3mf", expected)


def test_chain_64_a_sliced_file_from_before_a_change_of_shape() -> None:
    new = facts(thing("new shape"))
    story = with_project(new, saved=on(15), drop="d")
    story.sliced("s.gcode.3mf", facts(thing("old shape")), sliced=on(14), drop="d")

    assert story.of("s.gcode.3mf") is OLD
    assert story.rows("s.gcode.3mf") == ["shape"]


def test_chain_64_without_shapes_the_dates_say_why_it_could_not_be_checked() -> None:
    for saved, sliced, expected in (
        (on(15), on(14), DateOutcome.PROJECT_SAVED_AFTER),
        (None, on(14), DateOutcome.PROJECT_WITHOUT_DATE),
        (on(15, None), on(15, None), DateOutcome.PROJECT_SAVED_THAT_DAY),
    ):
        story = with_project(facts(thing("new shape")), saved=saved, drop="d")
        story.sliced("s.gcode", notes(), sliced=sliced, drop="d")
        assert (story.of("s.gcode"), outcome(story, "s.gcode")) == (NOT_CONFIRMED, expected)

        story.tick("s.gcode")
        assert story.of("s.gcode") is CURRENT


def test_chain_64_a_version_of_12_january_is_known() -> None:
    story = with_project(facts(walls="3"), saved=on(12))
    story.project("b.3mf", facts(walls="4"), saved=on(15))
    story.sliced("early.gcode", notes(), sliced=on(9), grams="1")
    story.sliced("between.gcode", notes(), sliced=on(14), grams="2")

    assert story.of("early.gcode") is OLD
    assert story.of("between.gcode") is NOT_CONFIRMED
    assert story.verdict("between.gcode").by_date.moments == (on(12), on(15))  # type: ignore[union-attr]


def test_chain_65_slice_export_and_only_then_save() -> None:
    story = with_project(saved=on(15, 12), drop="d")
    story.sliced("p.gcode", notes(), sliced=on(15, 10), drop="d")
    assert (story.of("p.gcode"), outcome(story, "p.gcode")) == (
        NOT_CONFIRMED,
        DateOutcome.PROJECT_SAVED_AFTER,
    )

    story.tick("p.gcode")
    assert story.in_use == ("p.gcode", CURRENT)


def test_chain_66_an_unticked_gcode_stands_beside() -> None:
    story = with_project(saved=on(10))
    story.sliced("s.gcode.3mf", facts(), grams="287.40")
    story.sliced("p.gcode", notes(), grams="286", sliced=on(11))

    assert story.in_use == ("s.gcode.3mf", CURRENT)
    assert (story.of("p.gcode"), story.place("p.gcode")) == (NOT_CONFIRMED, Place.BESIDE)


def test_chain_67_the_sliced_file_comes_before_its_project() -> None:
    story = with_project(facts(infill="15"), saved=on(10))
    story.sliced("s.gcode.3mf", facts(infill="15"), grams="287.40")
    story.sliced("n.gcode.3mf", facts(infill="25"), grams="300", sliced=on(12))
    assert story.in_use == ("s.gcode.3mf", CURRENT)
    assert (story.of("n.gcode.3mf"), story.place("n.gcode.3mf")) == (OLD, Place.BESIDE)

    story.project("b.3mf", facts(infill="25"), saved=on(14))
    assert story.of("s.gcode.3mf") is OLD
    assert story.in_use == ("n.gcode.3mf", CURRENT)


def test_chain_67_without_the_shape_it_waits_for_the_tick() -> None:
    for sliced in (on(5), on(12), on(20), None):
        story = with_project(facts(infill="15"), saved=on(10))
        story.sliced("s.gcode.3mf", facts(infill="15"), grams="287.40")
        story.sliced("n.gcode", notes(infill="25"), grams="300", sliced=sliced)
        assert (story.of("n.gcode"), story.place("n.gcode")) == (OLD, Place.BESIDE)

        story.project("b.3mf", facts(infill="25"), saved=on(14))
        assert story.of("n.gcode") is NOT_CONFIRMED


def test_chain_68_a_project_comes_for_a_plain_stl_with_a_ticked_gcode() -> None:
    def ticked(**named: str) -> PlateStory:
        story = PlateStory(is_project=False)
        story.sliced("p.gcode", notes(None, **named), sliced=on(2), ticked=True)
        assert story.in_use == ("p.gcode", CURRENT)
        story.project("a.3mf", facts(infill="25"), saved=on(12))

        return story

    silent = ticked()
    assert silent.of("p.gcode") is NOT_CONFIRMED
    assert Row.INFILL in silent.verdict("p.gcode").not_checked
    assert silent.verdict("p.gcode").by_date is None

    assert ticked(infill="15").of("p.gcode") is OLD


def test_chain_68_typed_figures_instead() -> None:
    story = PlateStory(is_project=False)
    story.typed()
    assert story.in_use == ("typed", CURRENT)

    story.project("a.3mf", facts(infill="25"), saved=on(12))
    assert story.in_use == ("typed", COULDNT_COMPARE)


def test_chain_69_an_stl_after_a_ticked_file_without_a_shape() -> None:
    for answer, expected in (
        (ShapeAnswer.YES, CURRENT),
        (ShapeAnswer.NO, OLD),
        (ShapeAnswer.UNKNOWN, OLD),
    ):
        story = PlateStory(None)
        story.sliced("s.gcode.3mf", notes(infill="15"), ticked=True)
        assert story.in_use == ("s.gcode.3mf", CURRENT)

        story.shape("a1", "round", "round.stl", day=12)
        assert story.of("s.gcode.3mf") is NOT_CONFIRMED

        story.shape_answer("s.gcode.3mf", answer)
        assert story.in_use == ("s.gcode.3mf", expected)
        assert story.verdict("s.gcode.3mf").shape_not_checked


def test_chain_70_typed_figures_follow_the_walls_of_the_project() -> None:
    story = with_project(facts(walls="3"), saved=on(10))
    story.typed()
    assert story.in_use == ("typed", CURRENT)

    story.project("b.3mf", facts(walls="4"), saved=on(11))
    assert story.in_use == ("typed", OLD)

    story.project("c.3mf", facts(walls="3"), saved=on(12))
    assert story.in_use == ("typed", CURRENT)


# --- 71 to 80 -------------------------------------------------------------------------------------


def test_chain_71_a_deleted_file_keeps_its_figures_and_its_tick() -> None:
    story = with_project(saved=on(10))
    story.sliced("p.gcode", notes(), sliced=on(11), ticked=True)
    story.gone("p.gcode", Gone.DELETED)
    assert story.in_use == ("p.gcode", CURRENT)

    story.sliced("other.gcode", notes(), grams="21", sliced=on(12))
    assert story.in_use == ("p.gcode", CURRENT)
    assert story.place("other.gcode") is Place.BESIDE

    story.tick("other.gcode")
    assert story.in_use == ("other.gcode", CURRENT)
    assert story.place("p.gcode") is Place.HISTORY


def test_chain_72_a_new_sliced_file_with_the_same_settings() -> None:
    story = with_project(saved=on(10))
    story.sliced("s.gcode.3mf", facts(), grams="20")
    story.sliced("t.gcode.3mf", facts(), grams="21")
    assert story.in_use == ("t.gcode.3mf", CURRENT)
    assert story.place("s.gcode.3mf") is Place.HISTORY

    story.project("b.3mf", saved=on(12))
    assert story.in_use == ("t.gcode.3mf", CURRENT)


def test_chain_73_only_taking_a_revision_into_use_changes_the_plate() -> None:
    story = with_project(saved=on(10), grams="20")
    story.shape("a2", "square", "two.stl")
    assert story.in_use == ("a.3mf", CURRENT)

    story.use("a2")
    assert story.in_use == ("a.3mf", OLD)


def test_chain_74_a_gcode_from_between_two_versions() -> None:
    story = with_project(facts(walls="3"), saved=on(12))
    story.sliced("s.gcode.3mf", facts(walls="3"), grams="287.40")
    story.sliced("p.gcode", notes(), grams="280", sliced=on(14))
    assert story.in_use == ("s.gcode.3mf", CURRENT)

    story.project("b.3mf", facts(walls="4"), saved=on(15))
    assert story.of("s.gcode.3mf") is OLD
    assert story.in_use == ("p.gcode", NOT_CONFIRMED)
    assert outcome(story, "p.gcode") is DateOutcome.CHANGED_BETWEEN

    story.tick("p.gcode")
    assert story.in_use == ("p.gcode", CURRENT)


def test_chain_74_a_gcode_from_before_both_versions() -> None:
    story = with_project(facts(walls="3"), saved=on(12))
    story.sliced("s.gcode.3mf", facts(walls="3"), grams="287.40")
    story.sliced("p.gcode", notes(), grams="280", sliced=on(9))
    story.project("b.3mf", facts(walls="4"), saved=on(15))

    assert story.of("p.gcode") is OLD
    assert story.in_use == ("s.gcode.3mf", OLD)


def test_chain_75_the_tick_holds_again_when_the_infill_is_named_again() -> None:
    silent = facts(without=("infill",))
    story = with_project(facts(infill="15"), saved=on(10))
    story.sliced("p.gcode", notes(), sliced=on(11), ticked=True)
    assert story.of("p.gcode") is CURRENT

    story.project("b.3mf", silent, saved=on(12))
    assert story.of("p.gcode") is NOT_CONFIRMED

    story.project("c.3mf", facts(infill="15"), saved=on(13))
    assert story.of("p.gcode") is CURRENT


def test_chain_75_without_save_dates_each_project_is_asked_about() -> None:
    story = with_project(facts(infill="15"))
    story.sliced("p.gcode", notes(), ticked=True)
    story.project("b.3mf", facts(without=("infill",)))
    assert story.asks_about == ["b.3mf"]
    assert story.of("p.gcode") is CURRENT

    story.answer("b.3mf", new=True)
    assert story.of("p.gcode") is NOT_CONFIRMED

    story.project("c.3mf", facts(infill="15"))
    assert story.asks_about == ["c.3mf"]
    assert story.of("p.gcode") is NOT_CONFIRMED

    story.answer("c.3mf", new=True)
    assert story.of("p.gcode") is CURRENT


def test_chain_76_the_no_was_about_the_other_shape() -> None:
    story = PlateStory(None)
    story.sliced("p.gcode", notes(), sliced=on(5))
    story.shape("a1", "wrong", "wrong.stl", day=6)
    story.shape_answer("p.gcode", ShapeAnswer.NO)
    assert story.of("p.gcode") is OLD

    story.shape("a2", "right", "right.stl", day=7)
    assert story.of("p.gcode") is OLD

    story.use("a2", day=8)
    assert story.of("p.gcode") is NOT_CONFIRMED

    story.tick("p.gcode")
    assert story.of("p.gcode") is CURRENT

    story.use("a1", day=9)
    assert story.of("p.gcode") is OLD


def test_chain_77_a_gcode_for_a_revision_that_is_not_in_use_yet() -> None:
    for ticked, expected in ((True, CURRENT), (False, NOT_CONFIRMED)):
        story = with_project(saved=on(10), grams="13.10")
        story.shape("c", "square", "c.stl", day=11, dated=True)
        story.sliced("c.gcode", notes(), given_to="c", ticked=ticked, sliced=on(12))
        assert story.in_use == ("a.3mf", CURRENT)
        assert story.place("c.gcode") is Place.BESIDE
        assert story.state.waits_for_revision(story.state.sets["c.gcode"].figures)

        story.use("c")
        assert story.in_use == ("c.gcode", expected)

        story.gone("c.gcode", Gone.MOVED)
        assert "c.gcode" not in story.state.sets

        # On b, that it was moved to, it is a new file without its tick.
        story.use("a1")
        story.sliced("moved.gcode", notes(), sliced=on(12), given_to="a1")
        assert story.in_use == ("a.3mf", CURRENT)
        assert story.of("moved.gcode") is NOT_CONFIRMED
        assert story.place("moved.gcode") is Place.BESIDE


def test_chain_78_a_white_gcode_on_a_black_plate() -> None:
    white = notes(replace(black(colour="White"), settings={}))
    story = with_project(saved=on(10), grams="133.14")
    story.sliced("w.gcode", white, grams="130", sliced=on(11))
    assert story.in_use == ("a.3mf", CURRENT)
    assert (story.of("w.gcode"), story.place("w.gcode")) == (OLD, Place.BESIDE)

    story.colour("White")
    assert story.rows("a.3mf") == ["colour"]
    assert story.of("w.gcode") is NOT_CONFIRMED

    story.tick("w.gcode")
    assert story.in_use == ("w.gcode", CURRENT)

    story.colour("Black", day=21)
    assert story.in_use == ("a.3mf", CURRENT)
    assert story.of("w.gcode") is OLD


def test_chain_79_an_older_file_with_figures_stays_old() -> None:
    story = with_project(facts(infill="25"), saved=on(15))
    story.project("sleeve.3mf", facts(infill="15"), saved=on(9), grams="13.10")

    def check() -> None:
        assert story.project_file == "a.3mf"
        assert story.of("sleeve.3mf") is OLD

    check()
    story.shape("a2", "square", "two.stl")
    story.use("a2")
    assert story.of("sleeve.3mf") is OLD
    story.use("a1")
    check()
    undone = story.colour("White")
    story.undo(undone)
    check()


def test_chain_80_a_project_that_was_changed_and_sliced() -> None:
    story = with_project(facts(infill="15"), saved=on(10), grams="13")
    story.project("b.3mf", facts(infill="25"), saved=on(11), grams="14")
    assert story.in_use == ("b.3mf", CURRENT)
    assert story.of("a.3mf") is OLD


def test_chain_80_without_dates_the_page_asks() -> None:
    story = with_project(facts(infill="15"), grams="13")
    story.project("b.3mf", facts(infill="25"), grams="14")
    assert story.asks_about == ["b.3mf"]
    assert story.in_use == ("a.3mf", CURRENT)
    assert (story.of("b.3mf"), story.place("b.3mf")) == (COULDNT_COMPARE, Place.BESIDE)

    story.answer("b.3mf", new=True)
    assert story.in_use == ("b.3mf", CURRENT)
    assert story.of("a.3mf") is OLD


# --- 81 to 90 -------------------------------------------------------------------------------------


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
