"""The chains 91 to 101 of docs/design/D3.md: shapes, moves and gone files, on the rule."""

from filamentry.imports.figures.by_date import DateOutcome
from filamentry.imports.figures.events import FileReadAgain
from filamentry.imports.figures.facts import Moment
from filamentry.imports.figures.place import Place
from filamentry.imports.figures.state import Reason, State
from filamentry.imports.figures.which_project import Gone
from tests.test_imports_figures_support import PlateStory, facts, notes, on, stl, thing

CURRENT = State.CURRENT
OLD = State.OLD
NOT_CONFIRMED = State.NOT_CONFIRMED
COULDNT_COMPARE = State.COULDNT_COMPARE


def outcome(story: PlateStory, name: str) -> DateOutcome | None:
    by_date = story.verdict(name).by_date

    return by_date.outcome if by_date else None


def shape_of(story: PlateStory, revision: str) -> str | None:
    shapes = story.state.revisions[revision].current

    return shapes.shapes[0].shape if shapes else None


def test_chain_91_another_shape_is_added_to_a_revision() -> None:
    story = PlateStory()
    story.project("a.3mf", saved=on(10), grams="13.10")
    story.shape("a1", "wide", "wide.stl", day=12)
    assert story.in_use == ("a.3mf", OLD)
    assert story.rows("a.3mf") == ["shape"]
    assert (shape_of(story, "a1"), story.project_file) == ("wide", None)

    story.shape("a1", "wide", "wide.3mf", dated=True)
    story.project("wide.3mf", facts(thing("wide")), saved=on(13), grams="15")
    assert story.project_file == "wide.3mf"
    assert story.in_use == ("wide.3mf", CURRENT)


def test_chain_91_a_moved_file_never_changes_the_shape() -> None:
    story = PlateStory()
    story.project("a.3mf", saved=on(10), grams="13.10")
    story.project("wide.3mf", facts(thing("wide")), saved=on(13), grams="15", again=False)

    assert (shape_of(story, "a1"), story.project_file) == ("round", "a.3mf")
    assert story.in_use == ("a.3mf", CURRENT)
    assert (story.of("wide.3mf"), story.place("wide.3mf")) == (OLD, Place.BESIDE)
    assert not story.asks_about


def test_chain_92_the_project_is_deleted_or_moved() -> None:
    def without_project(how: Gone) -> PlateStory:
        story = PlateStory()
        story.project("hub.3mf", facts(infill="25"), saved=on(15))
        story.project("sleeve.3mf", facts(infill="15"), saved=on(9), grams="13")
        story.gone("hub.3mf", how)
        assert story.of("sleeve.3mf") is OLD

        story.shape("a2", "square", "two.stl")
        story.use("a2")
        story.use("a1")
        assert story.of("sleeve.3mf") is OLD
        assert story.state.project.file.gone is how  # type: ignore[union-attr]

        return story

    for how in Gone:
        later = without_project(how)
        later.project("new.3mf", facts(infill="15"), saved=on(20))
        assert (later.project_file, later.of("sleeve.3mf")) == ("new.3mf", CURRENT)

        older = without_project(how)
        older.project("old.3mf", facts(infill="15", walls="5"), saved=on(12))
        assert older.asks_about == ["old.3mf"]

        same = without_project(how)
        same.project("same.3mf", facts(infill="25"), saved=on(12))
        assert not same.asks_about


def test_chain_93_a_project_that_names_only_its_day() -> None:
    def with_project_of(saved: Moment) -> PlateStory:
        story = PlateStory()
        story.project("a.3mf", facts(walls="3"), saved=on(12))
        story.project("b.3mf", facts(walls="4"), saved=saved)
        story.sliced("p.gcode", notes(), sliced=on(15, 10))
        assert story.of("p.gcode") is NOT_CONFIRMED

        return story

    same_day = with_project_of(on(15, None))
    assert outcome(same_day, "p.gcode") is DateOutcome.PROJECT_SAVED_THAT_DAY
    same_day.tick("p.gcode")
    assert same_day.of("p.gcode") is CURRENT

    # The walls differ from the version of 12 January, so this names both dates.
    after = with_project_of(on(15, 16))
    assert outcome(after, "p.gcode") is DateOutcome.CHANGED_BETWEEN

    before = with_project_of(on(14, None))
    assert outcome(before, "p.gcode") is DateOutcome.AFTER_LAST_SAVE


def test_chain_93_without_an_earlier_version() -> None:
    story = PlateStory()
    story.project("b.3mf", facts(walls="4"), saved=on(15, 16))
    story.sliced("p.gcode", notes(), sliced=on(15, 10))

    assert outcome(story, "p.gcode") is DateOutcome.PROJECT_SAVED_AFTER


def test_chain_94_no_save_date_and_a_shape_that_came_later() -> None:
    undated = PlateStory()
    undated.project("a.3mf")
    undated.sliced("p.gcode", notes(), sliced=on(9))
    assert outcome(undated, "p.gcode") is DateOutcome.PROJECT_WITHOUT_DATE

    mesh = PlateStory()
    mesh.shape("a1", "round", "round.stl", day=20)
    mesh.sliced("p.gcode", notes(), sliced=on(9))
    assert outcome(mesh, "p.gcode") is DateOutcome.SHAPE_ADDED_AFTER

    for story in (undated, mesh):
        assert story.of("p.gcode") is NOT_CONFIRMED
        story.tick("p.gcode")
        assert story.of("p.gcode") is CURRENT


def _enclosure_again(saved_here: Moment | None, saved_new: Moment | None) -> PlateStory:
    story = PlateStory()
    story.project("nas.3mf", saved=saved_here, grams="133.14")
    story.project("nas-2.3mf", facts(thing("other")), saved=saved_new)

    return story


def test_chain_95_the_same_project_with_another_shape() -> None:
    undated = _enclosure_again(None, None)
    assert undated.asks_about == ["nas-2.3mf"]
    assert undated.in_use == ("nas.3mf", CURRENT)

    kept = _enclosure_again(None, None)
    kept.answer("nas-2.3mf", new=False)
    assert (kept.asks_about, kept.in_use) == ([], ("nas.3mf", CURRENT))

    new = _enclosure_again(None, None)
    new.answer("nas-2.3mf", new=True)
    assert new.in_use == ("nas.3mf", CURRENT)

    # What follows the answer (B33): the changed part gets a revision, which comes into use.
    new.shape("a2", None, "nas-2.3mf", entry=thing("other", "a2"))
    new.use("a2")
    new.project("nas-2.3mf", facts(thing("other", "a2")))
    assert new.project_file == "nas-2.3mf"
    assert new.in_use == ("nas.3mf", OLD)


def test_chain_95_save_dates_decide() -> None:
    for saved in (on(9), on(12)):
        story = _enclosure_again(on(10), saved)
        assert not story.asks_about
        assert (story.project_file, story.in_use) == ("nas.3mf", ("nas.3mf", CURRENT))


def test_chain_96_an_older_project_comes_with_its_own_sliced_file() -> None:
    def dropped(older_saved: Moment | None) -> PlateStory:
        story = PlateStory()
        story.project("here.3mf", facts(infill="25"), saved=on(15), grams="20")
        story.project("older.3mf", facts(infill="15"), saved=older_saved, drop="d")
        story.sliced("s.gcode.3mf", facts(infill="15"), drop="d", grams="13")
        assert story.in_use == ("here.3mf", CURRENT)
        assert (story.of("s.gcode.3mf"), story.place("s.gcode.3mf")) == (OLD, Place.BESIDE)

        return story

    assert dropped(on(9)).asks_about == []

    undated = dropped(None)
    assert undated.asks_about == ["older.3mf"]
    undated.answer("older.3mf", new=True)
    assert undated.in_use == ("s.gcode.3mf", CURRENT)
    assert undated.of("here.3mf") is OLD


def test_chain_97_the_project_is_moved_to_another_revision() -> None:
    b = PlateStory()
    b.project("hub.3mf", facts(infill="25"), saved=on(15), grams="20")
    b.sliced("s.gcode.3mf", facts(infill="15"), grams="13")
    moved = b.gone("hub.3mf", Gone.MOVED)
    assert b.of("s.gcode.3mf") is OLD
    assert b.state.project.file.gone is Gone.MOVED  # type: ignore[union-attr]
    assert "hub.3mf" not in b.state.sets

    c = PlateStory(is_project=False)
    c.project("hub.3mf", facts(infill="25"), saved=on(15), grams="20")
    assert (c.project_file, c.in_use) == ("hub.3mf", ("hub.3mf", CURRENT))

    b.undo(moved)
    assert b.in_use == ("hub.3mf", CURRENT)
    assert b.state.project.file.gone is None  # type: ignore[union-attr]


def _with_wide_shape() -> PlateStory:
    story = PlateStory()
    story.project("b.3mf", saved=on(10), grams="13.10")
    story.shape("a1", "wide", "wide.stl", day=12)
    assert story.in_use == ("b.3mf", OLD)

    return story


def test_chain_98_the_file_that_gave_the_shape_leaves() -> None:
    for how in Gone:
        story = _with_wide_shape()
        story.gone("wide.stl", how)
        assert (shape_of(story, "a1"), story.project_file) == ("round", "b.3mf")
        assert story.in_use == ("b.3mf", CURRENT)

        with_second = _with_wide_shape()
        with_second.shape("a1", "wide", "wide-2.stl", day=13)
        with_second.gone("wide.stl", how)
        assert shape_of(with_second, "a1") == "wide"
        assert with_second.in_use == ("b.3mf", OLD)


def test_chain_98_the_only_stl_is_gone() -> None:
    story = PlateStory(is_project=False)
    story.typed()
    story.gone("first.stl", Gone.DELETED)

    assert story.in_use == ("typed", CURRENT)
    assert shape_of(story, "a1") == "round"
    assert story.state.revisions["a1"].is_file_gone


def test_chain_99_a_nozzle_set_here_stays_until_the_whole_project_comes() -> None:
    story = PlateStory()
    story.project("nas.3mf", facts(nozzle="0.4"), saved=on(10))
    story.change(settings={"nozzle": "0.6"})
    story.project("plate-05.3mf", facts(nozzle="0.4"), saved=on(21), grams="133", whole=False)
    assert story.project_file == "plate-05.3mf"
    assert story.in_use == ("plate-05.3mf", OLD)
    assert story.rows("plate-05.3mf") == ["nozzle"]

    story.project("nas-2.3mf", facts(nozzle="0.4"), saved=on(22))
    assert story.in_use == ("plate-05.3mf", CURRENT)


def test_chain_99_the_file_of_a_model_with_one_part_is_the_whole_project() -> None:
    story = PlateStory()
    story.project("a.3mf", facts(nozzle="0.4"), saved=on(10))
    story.change(settings={"nozzle": "0.6"})
    story.project("b.3mf", facts(nozzle="0.4"), saved=on(21), grams="13")

    assert story.in_use == ("b.3mf", CURRENT)
    [replaced] = story.state.replaced
    assert (replaced.row.code, replaced.now, replaced.made_for) == ("nozzle", "0.4", "0.6")


def test_chain_100_a_renamed_sliced_file_is_never_the_project() -> None:
    """That it is recognised by its content is for the reader: chain 102."""
    story = PlateStory()
    story.project("a.3mf", facts(infill="25"), saved=on(10))
    story.sliced("frame.3mf", facts(infill="15"))

    assert (story.project_file, story.asks_about) == ("a.3mf", [])
    assert story.in_use == ("frame.3mf", OLD)


def test_chain_101_a_gcode_for_a_second_revision() -> None:
    story = PlateStory()
    story.project("a.3mf", saved=on(5))
    story.sliced("one.gcode", notes(), sliced=on(6), ticked=True)
    story.shape("a2", "square", "two.stl", day=20, entry=stl("square", "a2"))
    assert story.in_use == ("one.gcode", CURRENT)

    story.sliced("two.gcode", notes(), grams="21", sliced=on(9), given_to="a2")
    assert (story.of("two.gcode"), story.place("two.gcode")) == (NOT_CONFIRMED, Place.BESIDE)
    assert outcome(story, "two.gcode") is DateOutcome.SHAPE_ADDED_AFTER

    story.use("a2", day=21)
    assert story.of("one.gcode") is OLD
    assert story.in_use == ("two.gcode", NOT_CONFIRMED)

    story.tick("two.gcode")
    assert story.in_use == ("two.gcode", CURRENT)

    story.use("a1", day=22)
    assert story.in_use == ("one.gcode", CURRENT)
    assert story.of("two.gcode") is OLD
    assert story.verdict("two.gcode").reason is not Reason.PROJECT_QUESTION


def test_a_save_date_that_is_found_later_decides_an_open_question() -> None:
    """E17. An answer that was given stays."""

    def asked() -> PlateStory:
        story = PlateStory()
        story.project("a.3mf", facts(infill="15"), saved=on(10), grams="13")
        story.project("b.3mf", facts(infill="25"), grams="14")
        assert story.asks_about == ["b.3mf"]

        return story

    found = FileReadAgain("b.3mf", facts(infill="25"), saved_at=on(12))
    decided = asked()
    decided.add(found)
    assert (decided.asks_about, decided.project_file) == ([], "b.3mf")
    assert decided.in_use == ("b.3mf", CURRENT)

    answered = asked()
    answered.answer("b.3mf", new=False)
    answered.add(found)
    assert (answered.asks_about, answered.project_file) == ([], "a.3mf")
