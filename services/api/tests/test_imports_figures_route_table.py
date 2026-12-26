"""Criterion 38: every place where figures join a plate, with other infill, with infill missing on
one side and with infill missing on both. The table is data, so that other tests can run it again.
"""

from dataclasses import dataclass
from enum import StrEnum

import pytest

from filamentry.imports.figures.facts import PlateFacts
from filamentry.imports.figures.rows import Row
from filamentry.imports.figures.state import State, Verdict
from tests.test_imports_figures_support import PlateStory, facts, notes, on, thing


class Kind(StrEnum):
    OWN_FILE = "own_file"  # a 3MF with the figures it was sliced with (criterion 21)
    WITH_SHAPE = "with_shape"
    WITHOUT_SHAPE = "without_shape"
    PLATE_CHANGED = "plate_changed"  # figures that are about the plate as it was then
    NEW_PLATE = "new_plate"  # a new revision or plate, with a file that has figures of its own
    NOTHING_TO_COMPARE = "nothing_to_compare"


@dataclass(frozen=True)
class Route:
    """A row of "Every place where figures join a plate" in docs/design/D3.md."""

    number: int
    name: str
    kinds: tuple[Kind, ...]


ROUTES = (
    Route(1, "first import with own figures", (Kind.OWN_FILE,)),
    Route(2, "first import with a sliced file", (Kind.WITH_SHAPE, Kind.WITHOUT_SHAPE)),
    Route(3, "first import with .gcode files", (Kind.WITHOUT_SHAPE,)),
    Route(4, "the same, project here already", (Kind.WITHOUT_SHAPE,)),
    Route(5, "a shape with a .gcode", (Kind.WITHOUT_SHAPE,)),
    Route(6, "only a .gcode, new model", (Kind.NOTHING_TO_COMPARE,)),
    Route(7, ".gcode for a plate you have", (Kind.WITHOUT_SHAPE,)),
    Route(8, "a sliced file for another project", (Kind.WITH_SHAPE, Kind.WITHOUT_SHAPE)),
    Route(9, "a .gcode.3mf alone", (Kind.WITH_SHAPE, Kind.WITHOUT_SHAPE)),
    Route(10, "project you have, new sliced file", (Kind.WITH_SHAPE, Kind.WITHOUT_SHAPE)),
    Route(11, "exactly the same shape", (Kind.WITH_SHAPE,)),
    Route(12, "close shape, sliced again", (Kind.WITH_SHAPE,)),
    Route(13, "new revision of a one-part model", (Kind.NEW_PLATE,)),
    Route(14, "new revision of several parts", (Kind.NEW_PLATE,)),
    Route(15, "same project again without figures", (Kind.WITH_SHAPE,)),
    Route(16, "same project again with figures", (Kind.WITH_SHAPE,)),
    Route(17, "changed project with a sliced file", (Kind.WITH_SHAPE, Kind.WITHOUT_SHAPE)),
    Route(18, "a shape for a model without one", (Kind.PLATE_CHANGED,)),
    Route(19, "typed figures", (Kind.PLATE_CHANGED,)),
    Route(20, "a file for a saved link", (Kind.WITH_SHAPE,)),
    Route(21, "first look at a folder", (Kind.WITH_SHAPE,)),
    Route(22, "file in a watched folder", (Kind.WITH_SHAPE,)),
    Route(23, "review several", (Kind.WITH_SHAPE,)),
    Route(24, "same bytes again", (Kind.NOTHING_TO_COMPARE,)),
    Route(25, "a file added on the model page", (Kind.WITH_SHAPE, Kind.WITHOUT_SHAPE)),
    Route(26, "only a .gcode.3mf without a shape", (Kind.NOTHING_TO_COMPARE,)),
    Route(27, "a 3MF where a .gcode was", (Kind.WITHOUT_SHAPE,)),
    Route(28, "the last good print", (Kind.PLATE_CHANGED,)),
    Route(29, "figures on the pages of others", (Kind.PLATE_CHANGED, Kind.WITHOUT_SHAPE)),
    Route(30, "a part and its plate added later", (Kind.NEW_PLATE,)),
    Route(31, "a file moved to another revision", (Kind.WITH_SHAPE,)),
    Route(32, "the same .gcode for an equal plate", (Kind.WITHOUT_SHAPE,)),
    Route(33, "shape question or choice of figures", (Kind.PLATE_CHANGED,)),
    Route(34, "the project question, answered later", (Kind.WITH_SHAPE,)),
    Route(35, "another shape for a revision", (Kind.WITH_SHAPE,)),
)

CASES = [(route, kind) for route in ROUTES for kind in route.kinds]
NAMES = [f"{route.number}-{kind}" for route, kind in CASES]

FIFTEEN = facts(infill="15")
SILENT = facts(without=("infill",))


def test_the_table_has_every_route_once() -> None:
    assert [route.number for route in ROUTES] == list(range(1, 36))


def _with_file(project: PlateFacts, file: PlateFacts) -> Verdict:
    story = PlateStory()
    story.project("a.3mf", project, saved=on(10))
    story.sliced("figures", file)

    return story.verdict("figures")


def _plate_changed(before: PlateFacts, after: PlateFacts) -> Verdict:
    story = PlateStory()
    story.project("a.3mf", before, saved=on(10))
    story.typed("figures")
    story.project("b.3mf", after, saved=on(11))

    return story.verdict("figures")


def _new_revision(project: PlateFacts, own: PlateFacts) -> tuple[Verdict, Verdict]:
    """The new figures by their own file, and the ones of the revision before."""
    story = PlateStory()
    story.project("a.3mf", project, saved=on(10), grams="20")
    second = thing("square", "a2")
    story.shape("a2", None, "b.3mf", entry=second)
    story.use("a2")
    plate = PlateFacts((second,), own.filaments, own.settings, has_project=True)
    story.project("b.3mf", plate, saved=on(11), grams="21")

    return story.verdict("b.3mf"), story.verdict("a.3mf")


def _own_file(settings_here: PlateFacts, sliced_with: PlateFacts) -> Verdict:
    """The reader fills in what the settings for slicing don't name with the file's own value."""
    named = {**settings_here.settings, **sliced_with.settings}
    is_same = named == settings_here.settings
    story = PlateStory()
    story.project("a.3mf", settings_here, saved=on(10))
    made_for = PlateFacts(
        settings_here.objects,
        settings_here.filaments,
        named,
        content="content of a.3mf" if is_same else None,
        has_project=True,
    )
    story.sliced("figures", made_for)

    return story.verdict("figures")


@pytest.mark.parametrize(("route", "kind"), CASES, ids=NAMES)
def test_other_infill(route: Route, kind: Kind) -> None:
    other = facts(infill="25")

    match kind:
        case Kind.WITH_SHAPE:
            verdict = _with_file(FIFTEEN, other)
        case Kind.WITHOUT_SHAPE:
            verdict = _with_file(FIFTEEN, notes(infill="25"))
        case Kind.PLATE_CHANGED:
            verdict = _plate_changed(FIFTEEN, other)
        case Kind.OWN_FILE:
            verdict = _own_file(FIFTEEN, other)
        case Kind.NEW_PLATE:
            new, before = _new_revision(FIFTEEN, other)
            assert (new.state, before.state) == (State.CURRENT, State.OLD)
            return
        case Kind.NOTHING_TO_COMPARE:
            _nothing_is_compared()
            return

    assert verdict.state is State.OLD
    assert [one.row for one in verdict.differences] == [Row.INFILL]


@pytest.mark.parametrize(("route", "kind"), CASES, ids=NAMES)
def test_infill_missing_on_one_side(route: Route, kind: Kind) -> None:
    match kind:
        case Kind.WITH_SHAPE:
            for verdict in (_with_file(FIFTEEN, SILENT), _with_file(SILENT, FIFTEEN)):
                assert verdict.state is State.COULDNT_COMPARE
                assert verdict.not_checked == (Row.INFILL,)
        case Kind.WITHOUT_SHAPE:
            for verdict in (
                _with_file(FIFTEEN, notes()),
                _with_file(SILENT, notes(infill="15")),
            ):
                assert verdict.state is State.NOT_CONFIRMED
                assert Row.INFILL in verdict.not_checked
        case Kind.PLATE_CHANGED:
            for verdict in (_plate_changed(FIFTEEN, SILENT), _plate_changed(SILENT, FIFTEEN)):
                assert verdict.state is State.COULDNT_COMPARE
                assert verdict.not_checked == (Row.INFILL,)
        case Kind.OWN_FILE:
            assert _own_file(FIFTEEN, SILENT).state is State.CURRENT
        case Kind.NEW_PLATE:
            new, before = _new_revision(FIFTEEN, SILENT)
            assert (new.state, before.state) == (State.CURRENT, State.OLD)
        case Kind.NOTHING_TO_COMPARE:
            _nothing_is_compared()


@pytest.mark.parametrize(("route", "kind"), CASES, ids=NAMES)
def test_infill_missing_on_both_sides(route: Route, kind: Kind) -> None:
    match kind:
        case Kind.WITH_SHAPE:
            verdict = _with_file(SILENT, SILENT)
        case Kind.PLATE_CHANGED:
            verdict = _plate_changed(SILENT, SILENT)
        case Kind.OWN_FILE:
            verdict = _own_file(SILENT, SILENT)
        case Kind.NEW_PLATE:
            verdict, before = _new_revision(SILENT, SILENT)
            assert before.state is State.OLD
        case Kind.WITHOUT_SHAPE:
            verdict = _with_file(SILENT, notes())
            assert verdict.state is State.NOT_CONFIRMED
            assert Row.INFILL in verdict.missing_in_both
            return
        case Kind.NOTHING_TO_COMPARE:
            _nothing_is_compared()
            return

    assert verdict.state is State.CURRENT
    assert verdict.missing_in_both == (Row.INFILL,)


def _nothing_is_compared() -> None:
    """Only a file without a shape, for a plate of which nothing is known."""
    story = PlateStory(None)

    for name, infill in (("one.gcode", "15"), ("two.gcode", "25")):
        story.sliced(name, notes(infill=infill))
        verdict = story.verdict(name)
        assert verdict.state is State.NOT_CONFIRMED
        assert not (verdict.differences or verdict.not_checked or verdict.missing_in_both)


def test_two_files_without_any_setting_could_not_be_compared() -> None:
    bare = PlateFacts(facts().objects, facts().filaments, has_project=True)
    verdict = _with_file(bare, bare)

    assert verdict.state is State.COULDNT_COMPARE


def test_a_shape_that_was_not_read_is_never_the_same() -> None:
    story = PlateStory()
    story.project("a.3mf", facts(thing(None, unread_in="a")), saved=on(10))
    story.sliced("figures", facts(thing(None, unread_in="b")))

    assert story.of("figures") is State.COULDNT_COMPARE
