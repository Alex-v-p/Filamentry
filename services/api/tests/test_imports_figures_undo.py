"""Contents, copies and links after an undo: worked out from what still stands, on the rule alone.

The library says which part a revision is, and undoes a merge itself. The plate is told about that,
and never gets a new number of copies with it.
"""

from collections import Counter
from collections.abc import Iterator
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from random import Random

import pytest

from filamentry.imports.figures.events import (
    ContentsSet,
    FileJoined,
    Numbered,
    PartsLinked,
    PlateChanged,
    ProjectKept,
    ShapeGiven,
)
from filamentry.imports.figures.facts import FULL_SIZE, Placement, PlateFacts, PlateObject
from filamentry.imports.figures.state import State
from filamentry.imports.figures.which_project import ProjectFile
from tests.test_imports_figures_support import PlateStory, facts, notes, on, stl, thing

CURRENT = State.CURRENT
OLD = State.OLD
COULDNT_COMPARE = State.COULDNT_COMPARE

# --- Helpers --------------------------------------------------------------------------------------


def rail(copies: int) -> PlateObject:
    return thing("square", "b1", "b", copies=copies)


def lid(copies: int = 1) -> PlateObject:
    """An object that nobody linked to a part yet."""
    return replace(thing("lid", None, None, copies=copies), name="lid")


def frame_and_rail(frame: int, rails: int, *others: PlateObject, infill: str = "15") -> PlateFacts:
    return facts(thing(copies=frame), rail(rails), *others, infill=infill)


def of_revision(objects: tuple[PlateObject, ...]) -> dict[str | None, int]:
    copies: Counter[str | None] = Counter()

    for one in objects:
        copies[one.revision] += one.copies

    return dict(copies)


def copies_in(story: PlateStory) -> dict[str | None, int]:
    return of_revision(story.state.contents)


def merge(story: PlateStory) -> None:
    """The rail becomes the frame, which prints its own revision."""
    story.link_parts({"b1": "a"}, merged="b")
    story.use("a1")


def undo_merge(story: PlateStory) -> None:
    story.link_parts({"b1": "b"})
    story.use("b1", "b")


def link_lid(story: PlateStory) -> None:
    story.shape("c1", "lid", "lid.stl", part="c")
    story.add(PartsLinked(links=(PlateObject((), part="c", revision="c1", name="lid"),)))


# --- A project that is undone ---------------------------------------------------------------------


def test_a_second_undo_never_brings_back_a_rejected_project() -> None:
    story = PlateStory()

    for name, day, infill in (("a", 10, "15"), ("b", 15, "25"), ("c", 20, "40")):
        story.project(name, facts(infill=infill), saved=on(day), grams="20")

    story.add(ProjectKept("b", "c"))
    assert (story.project_file, story.in_use) == ("b", ("b", CURRENT))

    undone = story.add(ProjectKept("a", "b"))
    assert (story.project_file, story.in_use) == ("a", ("a", CURRENT))

    story.undo(undone)
    assert (story.project_file, story.in_use) == ("b", ("b", CURRENT))


def test_a_rejected_project_stays_that_of_a_revision_that_only_it_holds() -> None:
    story = PlateStory()
    story.project("a", saved=on(10), grams="20")
    story.project("b", facts(thing("square", "a2")), saved=on(15), grams="30")
    story.add(ProjectKept("a", "b"))
    story.use("a2")

    assert (story.project_file, story.in_use) == ("b", ("b", CURRENT))


def test_an_undone_project_takes_its_parts_and_copies_along() -> None:
    story = PlateStory()
    story.project("a", facts(infill="15"), saved=on(10), grams="20")
    before = copies_in(story)
    story.project("b", facts(thing(copies=2), lid(), infill="25"), saved=on(15), grams="30")
    link_lid(story)
    assert copies_in(story) == {"a1": 2, "c1": 1}
    assert story.in_use == ("b", CURRENT)

    story.add(ProjectKept("a", "b"))
    assert copies_in(story) == before == {"a1": 1}
    assert story.in_use == ("a", CURRENT)


def test_an_object_that_is_linked_later_brings_no_earlier_project_back() -> None:
    story = PlateStory()
    story.shape("c1", "lid", "lid.stl", part="c")
    known = replace(lid(), part="c", revision="c1")
    story.project("a", facts(thing(), known, infill="15"), saved=on(10), grams="20")
    story.project("b", facts(thing(copies=2), lid(), infill="25"), saved=on(15), grams="30")
    link_lid(story)

    assert copies_in(story) == {"a1": 2, "c1": 1}
    assert (story.project_file, story.in_use) == ("b", ("b", CURRENT))


def test_a_link_is_not_that_of_another_shape_under_the_same_name() -> None:
    story = PlateStory()
    story.project("a", saved=on(10), grams="20")
    as_linked = PlateObject(
        (Placement(0, placed_shape="square"),), part="z", revision="z1", name="a"
    )
    story.add(PartsLinked(links=(as_linked,)))

    assert copies_in(story) == {"a1": 1}


# --- Parts that are merged, and one that is undone ------------------------------------------------


@pytest.mark.parametrize("has_project", [False, True])
def test_undoing_the_copies_after_a_merge(has_project: bool) -> None:
    story = PlateStory(None)

    if has_project:
        story.project("a", frame_and_rail(1, 3), saved=on(10), grams="20")
    else:
        story.add(ContentsSet((thing(), rail(3)), on(2)))

    copies = story.change(copies={"a": 2})
    merge(story)
    assert copies_in(story) == {"a1": 5}

    # Undoing the merge gives each part its own number again.
    undo_merge(story)
    assert copies_in(story) == {"a1": 2, "b1": 3}

    merge(story)
    story.undo(copies)
    assert copies_in(story) == {"a1": 4}

    undo_merge(story)
    assert copies_in(story) == {"a1": 1, "b1": 3}

    if has_project:
        assert story.in_use == ("a", CURRENT)


def test_a_number_for_merged_parts_only_counts_for_both_when_it_can_be_shared() -> None:
    story = PlateStory(None)
    story.add(ContentsSet((thing(), rail(3)), on(2)))
    merge(story)
    story.change(copies={"a": 8})
    undo_merge(story)
    assert copies_in(story) == {"a1": 2, "b1": 6}

    # 7 is not a number of frames and three times as many rails.
    merge(story)
    story.change(copies={"a": 7})
    assert copies_in(story) == {"a1": 7}
    undo_merge(story)
    assert copies_in(story) == {"a1": 1, "b1": 3}

    story.change(copies={"b": 5})
    assert copies_in(story) == {"a1": 1, "b1": 5}


@pytest.mark.parametrize("was_split_off", [False, True])
@pytest.mark.parametrize("has_project", [False, True])
def test_undoing_a_merge_is_not_a_split(has_project: bool, was_split_off: bool) -> None:
    story = PlateStory(None)
    pieces = frame_and_rail(1, 3)

    if was_split_off:
        story.use("b1")
        story.link_parts({"b1": "b"})

    if has_project:
        story.project("a", pieces, saved=on(10), grams="20")
    else:
        story.add(ContentsSet(pieces.objects or (), on(2), is_entered=True))
        story.typed("before")

    assert copies_in(story) == {"a1": 1, "b1": 3}
    before = story.in_use
    assert before[1] is CURRENT

    merge(story)
    story.typed("while merged", grams="44")
    assert (copies_in(story), story.in_use) == ({"a1": 4}, ("while merged", CURRENT))

    undo_merge(story)
    assert copies_in(story) == {"a1": 1, "b1": 3}
    assert story.of("while merged") is OLD
    assert story.in_use == before


@pytest.mark.parametrize("split_off", ["a1", "a2"])
def test_a_plate_prints_the_same_revision_when_a_part_is_split(split_off: str) -> None:
    story = PlateStory()
    story.project("a", facts(thing(copies=2)), saved=on(10), grams="20")
    story.change(copies={"a": 3})
    story.use("a2")
    story.link_parts({split_off: "new"})
    story.use(split_off, "new")

    assert copies_in(story) == {"a2": 3}
    assert story.in_use == ("a", OLD)


def test_a_merge_into_a_part_that_the_plate_never_held_is_no_split() -> None:
    story = PlateStory()
    story.project("a", saved=on(10), grams="20")
    parts = story.state.parts

    assert parts.split_off({"a1": "z"}, merged={"a"}) == frozenset()
    assert parts.split_off({"a1": "z"}) == {"a1"}

    story.link_parts({"a1": "z"}, merged="a")
    story.use("z1", "z")
    assert (copies_in(story), story.of("a")) == ({"z1": 1}, OLD)

    story.link_parts({"a1": "a"})
    assert copies_in(story) == {"a1": 1}
    assert story.in_use == ("a", CURRENT)


def test_a_split_that_is_put_back_is_a_split_again() -> None:
    story = PlateStory()
    story.project("a", saved=on(10), grams="20")
    story.use("a2")
    story.link_parts({"a1": "new"})
    assert copies_in(story) == {"a2": 1}

    # Undone, and then the other one is printed.
    story.link_parts({"a1": "a"})
    story.use("a1")
    story.link_parts({"a1": "new"})
    assert copies_in(story) == {"a1": 1}


def test_a_merge_that_is_undone_gives_back_the_revision_from_before() -> None:
    story = PlateStory()
    story.project("a", saved=on(10), grams="20")
    story.link_parts({"b1": "a"}, merged="b")
    story.use("b1")
    assert (copies_in(story), story.of("a")) == ({"b1": 1}, OLD)

    story.link_parts({"b1": "b"})
    assert copies_in(story) == {"a1": 1}
    assert story.in_use == ("a", CURRENT)


def test_a_number_that_was_set_goes_along_with_a_new_revision() -> None:
    story = PlateStory()
    story.project("a", saved=on(10))
    story.change(copies={"a": 3})
    story.project("b", facts(thing("square", "a2")), saved=on(15), whole=False, grams="20")
    story.use("a2")

    assert copies_in(story) == {"a2": 3}
    assert story.of("b") is OLD


# --- One part with several objects ----------------------------------------------------------------


def two_objects(first: str, second: str, *copies: int) -> PlateFacts:
    return facts(
        *(
            replace(thing(shape, copies=number), name=name)
            for name, shape, number in zip("xy", (first, second), copies, strict=True)
        )
    )


def with_two_objects(first: str, second: str) -> PlateStory:
    """One part of two pieces, which the file lists apart."""
    story = PlateStory(None)
    shapes = tuple(stl(shape) for shape in dict.fromkeys((first, second)))
    story.add(ShapeGiven("a1", "a", shapes, "a", on(10)))
    story.project(
        "a", two_objects(first, second, 1, 1), saved=on(10), grams="20", gives_shape=False
    )
    assert copies_in(story) == {"a1": 2}

    return story


@pytest.mark.parametrize("second", ["round", "square"])
@pytest.mark.parametrize("copies", [1, 2, 3, 4])
def test_copies_of_a_part_are_shared_by_its_objects(second: str, copies: int) -> None:
    story = with_two_objects("round", second)
    story.change(copies={"a": copies})

    assert of_revision(story.state.now().facts.objects or ()) == {"a1": copies}
    assert copies_in(story) == {"a1": copies}
    assert story.of("a") is (CURRENT if copies == 2 else OLD)

    if copies == 4:
        story.sliced("four", two_objects("round", second, 2, 2))
        assert story.in_use == ("four", CURRENT)


def turned() -> PlateObject:
    """On another side."""
    return replace(thing(), placements=(replace(thing().placements[0], down=FULL_SIZE),))


def half() -> PlateObject:
    placed = replace(thing().placements[0], scale=(Decimal("0.5"),) * 3, placed_shape="half")

    return replace(thing(), placements=(placed,))


@pytest.mark.parametrize("other", [half(), turned()], ids=["scale", "side"])
@pytest.mark.parametrize("is_one_object", [False, True])
def test_copies_keep_the_scale_and_side_of_each_piece(
    other: PlateObject, is_one_object: bool
) -> None:
    def pieces(whole: int, others: int) -> PlateFacts:
        first = thing(copies=whole)
        [placed] = other.placements
        placements = (replace(placed, copies=others),)

        if is_one_object:
            return facts(replace(first, placements=(*first.placements, *placements)))

        return facts(replace(first, name="x"), replace(other, placements=placements, name="y"))

    story = PlateStory(None)
    story.add(ShapeGiven("a1", "a", (stl("round"),), "a", on(10)))
    story.project("a", pieces(1, 1), saved=on(10), grams="20", gives_shape=False)
    assert story.in_use == ("a", CURRENT)

    # Nobody knows which of the two there are more of.
    odd = story.change(copies={"a": 3})
    story.sliced("three alike", facts(thing(copies=3)), grams="60")
    story.sliced("one and two", pieces(1, 2), grams="40")
    assert CURRENT not in (story.of("three alike"), story.of("one and two"))
    story.undo(odd)

    story.change(copies={"a": 4})
    story.sliced("four alike", facts(thing(copies=4)), grams="80")
    assert story.of("four alike") is OLD

    story.sliced("two of each", pieces(2, 2), grams="50")
    assert story.in_use == ("two of each", CURRENT)


def test_a_number_that_does_not_divide_over_the_objects_is_never_the_same() -> None:
    story = with_two_objects("round", "square")
    story.change(copies={"a": 3})
    story.sliced("three", two_objects("round", "square", 1, 2))
    assert story.of("three") is COULDNT_COMPARE

    story.sliced("other shape", two_objects("round", "hexagon", 1, 2))
    assert story.of("other shape") is OLD

    # The way out: figures for the plate as it is.
    story.typed()
    assert story.in_use == ("typed", CURRENT)


def test_a_new_slice_of_merged_parts_with_a_number_set_here() -> None:
    story = PlateStory(None)
    story.project("a", frame_and_rail(1, 3), saved=on(10))
    story.change(copies={"a": 2})
    merge(story)
    assert copies_in(story) == {"a1": 5}

    story.add(ShapeGiven("a1", "a", (stl("square"),), "b", on(10), is_accepted_beside=True))
    new = two_objects("round", "square", 2, 3)
    story.project("b", new, saved=on(15), grams="50", whole=False, gives_shape=False)
    assert copies_in(story) == {"a1": 5}
    assert story.in_use == ("b", CURRENT)


@pytest.mark.parametrize(("day", "project"), [(15, "new"), (5, "a")])
def test_a_project_that_comes_while_parts_are_merged(day: int, project: str) -> None:
    story = PlateStory(None)
    story.project("a", frame_and_rail(1, 3), saved=on(10), grams="20")
    merge(story)
    known = replace(lid(), part="c", revision="c1")
    story.project("new", frame_and_rail(2, 2, known), saved=on(day), grams="30")
    undo_merge(story)

    expected = {"a1": 2, "b1": 2, "c1": 1} if project == "new" else {"a1": 1, "b1": 3}
    assert copies_in(story) == expected
    assert (story.project_file, story.in_use) == (project, (project, CURRENT))


# --- Copies set around a merge (D10 "Merge and split", criterion 55) ------------------------------


def two_alike(frames: int, rails: int, infill: str = "15") -> PlateFacts:
    """Parts are merged when they have the same shape."""
    return facts(thing(copies=frames), thing("round", "b1", "b", copies=rails), infill=infill)


def one_frame_and_three_rails(*, has_project: bool) -> PlateStory:
    story = PlateStory(None)

    if has_project:
        story.project("file", two_alike(1, 3), saved=on(10), grams="20")
    else:
        story.shape("a1", "round", "a.stl")
        story.shape("b1", "round", "b.stl", part="b")
        contents = (PlateObject(part="a", revision="a1"), as_copies("b1", "b", 3))
        story.add(ContentsSet(contents, on(2), is_entered=True))
        story.typed("file", grams="20")

    return story


def as_copies(revision: str, part: str, copies: int) -> PlateObject:
    return PlateObject((Placement(copies),), part=part, revision=revision)


# The frames that were set before the merge, what was set after it, and what its undo gives.
COPIES_AROUND_A_MERGE = [
    (2, (7,), (2, 3), OLD),
    (2, (8,), (2, 3), OLD),
    (2, (10,), (4, 6), CURRENT),
    (None, (7,), (1, 3), OLD),
    (None, (8,), (2, 6), CURRENT),
    (2, (10, 7), (2, 3), OLD),
    (2, (7, 10), (4, 6), CURRENT),
    (2, (10, 8, 15), (6, 9), CURRENT),
    (2, (), (2, 3), CURRENT),
]


@pytest.mark.parametrize("has_project", [False, True])
@pytest.mark.parametrize("is_entered", [False, True])
@pytest.mark.parametrize(("before", "after", "expected", "state"), COPIES_AROUND_A_MERGE)
def test_undoing_a_merge_after_the_copies_changed(
    before: int | None,
    after: tuple[int, ...],
    expected: tuple[int, int],
    state: State,
    is_entered: bool,
    has_project: bool,
) -> None:
    story = one_frame_and_three_rails(has_project=has_project)

    if before is not None:
        story.change(copies={"a": before})

    merge(story)

    for number in after:
        if is_entered:
            story.add(ContentsSet((as_copies("a1", "a", number),), on(20), True, True))
        else:
            story.change(copies={"a": number})

    story.typed("merged", grams="44")
    merged = copies_in(story)
    assert story.in_use == ("merged", CURRENT)

    undo_merge(story)
    assert copies_in(story) == dict(zip(("a1", "b1"), expected, strict=True))
    assert story.of("merged") is state
    assert (story.of("file") is CURRENT) == (expected == (1, 3))

    # The undo is undone.
    merge(story)
    assert copies_in(story) == merged
    assert story.of("merged") is CURRENT


@pytest.mark.parametrize(
    ("number", "expected", "state"),
    [(None, (2, 2), CURRENT), (7, (2, 2), OLD), (8, (4, 4), CURRENT)],
)
def test_the_whole_project_after_a_merge_goes_first(
    number: int | None, expected: tuple[int, int], state: State
) -> None:
    story = one_frame_and_three_rails(has_project=True)
    story.change(copies={"a": 2})
    merge(story)
    story.change(copies={"a": 10})
    story.typed("before", grams="44")
    story.project("new", two_alike(2, 2, "25"), saved=on(15), grams="30")
    assert copies_in(story) == {"a1": 4}

    if number is not None:
        story.change(copies={"a": number})

    story.typed("after", grams="50")
    undo_merge(story)
    assert copies_in(story) == {"a1": expected[0], "b1": expected[1]}
    assert (story.project_file, story.of("before")) == ("new", OLD)
    assert story.of("after") is state


def test_a_ticked_gcode_for_merged_parts_stays_current_when_the_copies_are_shared() -> None:
    story = one_frame_and_three_rails(has_project=True)
    merge(story)
    story.change(copies={"a": 8})
    story.sliced("gcode", notes(), ticked=True)
    undo_merge(story)
    assert (copies_in(story), story.of("gcode")) == ({"a1": 2, "b1": 6}, CURRENT)

    story.change(copies={"a": 5})
    assert story.of("gcode") is OLD


@pytest.mark.parametrize("infill", ["15", "25"])
def test_another_project_while_merged_makes_typed_figures_old(infill: str) -> None:
    story = one_frame_and_three_rails(has_project=True)
    merge(story)
    story.typed("merged", grams="44")
    new = two_alike(1, 3, infill)
    story.project("new", new, saved=on(15), whole=False)
    undo_merge(story)

    assert story.of("merged") is (CURRENT if infill == "15" else OLD)


def test_other_copies_of_parts_that_were_merged_are_another_plate() -> None:
    story = one_frame_and_three_rails(has_project=True)
    merge(story)
    undo_merge(story)
    story.change(copies={"a": 3, "b": 1})
    assert story.of("file") is OLD


def test_parts_with_other_shapes_are_never_the_same_after_a_merge() -> None:
    story = PlateStory(None)
    story.project("file", frame_and_rail(1, 3), saved=on(10), grams="20")
    merge(story)
    story.change(copies={"a": 8})
    story.typed("merged", grams="44")
    undo_merge(story)
    assert (copies_in(story), story.of("merged")) == ({"a1": 2, "b1": 6}, OLD)


# --- Any order ------------------------------------------------------------------------------------


class RandomStory:
    """A plate to which anything happens. What is undone goes away as the app does it."""

    def __init__(self, seed: int, *, is_one_shape: bool = False) -> None:
        self.random = Random(seed)  # noqa: S311 - only the order of a test
        # Parts with one shape can be merged without any change for the figures.
        self.is_one_shape = is_one_shape
        self.story = PlateStory(None)

        # The rail can have been a revision of the frame before, split off to a part of its own.
        if self.random.random() < 0.5:
            self.story.use("b1")
            self.story.link_parts({"b1": "b"})

        self.story.project("start", self.plate(1, 3), saved=on(1), grams="20")
        self.files = 0
        self.is_merged = False
        self.is_linked = False
        # Per project that took the place of another one by itself, the file that it replaced.
        self.replaced: dict[int, str] = {}
        # Per file that lost because the owner said so, the event about it.
        self.rejected: dict[int, int] = {}
        self.start = self.seen()
        # What can be undone, and the events that were left out and can be put back.
        self.done: dict[int, Numbered] = {}
        self.taken_back: dict[int, Numbered] = {}
        self.possible = [
            self.new_project,
            self.set_copies,
            self.link,
            self.merge_or_split,
            self.undo,
            self.put_back,
            self.type_figures,
            self.slice_alike,
        ]

    def seen(self) -> tuple[object, ...]:
        state = self.story.state

        return (
            copies_in(self.story),
            self.story.project_file,
            dict(state.changes.copies),
            state.now().facts,
        )

    def acts(self) -> Iterator[str]:
        for _ in range(12):
            act = self.random.choice(self.possible)
            act()

            yield act.__name__

    def plate(
        self, frames: int, rails: int, *others: PlateObject, infill: str = "15"
    ) -> PlateFacts:
        """The frame is one object, or it is also there under another name or at another scale."""
        if self.is_one_shape:
            pieces = (thing(copies=frames), thing("round", "b1", "b", copies=rails))

            return facts(*pieces, *others, infill=infill)

        second = self.random.choice([None, thing(), half()])
        copies = self.random.randint(1, 2)
        more = [] if second is None else [replace(second, name="second")]
        of_frame = [
            replace(one, placements=(replace(one.placements[0], copies=copies),)) for one in more
        ]

        return frame_and_rail(frames, rails, *of_frame, *others, infill=infill)

    def new_project(self) -> None:
        self.files += 1
        name = f"file {self.files}"
        others = (self.lid(),) if self.random.random() < 0.5 else ()
        plate = self.plate(
            self.random.randint(1, 3),
            self.random.randint(1, 3),
            *others,
            infill=self.random.choice(["15", "25"]),
        )
        here = self.story.project_file
        number = self.story.project(
            name,
            plate,
            saved=on(1 + self.files),
            grams=str(20 + self.files),
            whole=self.random.random() < 0.5,
        )
        self.remember(number)

        if here is not None and self.story.project_file == name:
            self.replaced[number] = here

        # The file calls the parts what it did; the library knows better.
        self.tell_parts()

    def set_copies(self) -> None:
        part = "a" if self.is_merged else self.random.choice("ab")
        self.remember(self.story.change(copies={part: self.random.randint(1, 6)}))

    def type_figures(self) -> None:
        self.remember(self.story.typed(f"typed {self.story.last_number}"))

    def slice_alike(self) -> None:
        """The number of frames that is on the plate, all of them at 100 %."""
        copies = copies_in(self.story)
        rail_shape = "round" if self.is_one_shape else "square"
        rails = thing(rail_shape, "b1", "b", copies=copies.get("b1", 1))
        plate = facts(thing(copies=copies.get("a1", 1)), rails)
        self.remember(self.story.sliced(f"slice {self.story.last_number}", plate))

    def lid(self) -> PlateObject:
        """A new file has the links that are known."""
        entry = lid(self.random.randint(1, 2))

        return replace(entry, part="c", revision="c1") if self.is_linked else entry

    def link(self) -> None:
        self.is_linked = True
        link_lid(self.story)

    def merge_or_split(self) -> None:
        self.is_merged = not self.is_merged
        self.tell_parts()

    def tell_parts(self) -> None:
        if self.is_merged:
            merge(self.story)
        else:
            undo_merge(self.story)

    def undo(self) -> None:
        if self.done:
            self.take_back(self.random.choice(list(self.done)))

    def take_back(self, number: int) -> None:
        self.taken_back[number] = undone = self.done.pop(number)

        # A project by its date is undone with its file still there.
        if (
            isinstance(undone.event, FileJoined)
            and number in self.replaced
            and self.random.random() < 0.5
        ):
            kept = ProjectKept(self.replaced[number], undone.event.file)
            self.rejected[number] = self.story.add(kept)
        else:
            self.story.undo(number)

    def put_back(self) -> None:
        if self.taken_back:
            number = self.random.choice(list(self.taken_back))
            self.done[number] = self.taken_back.pop(number)

            if number in self.rejected:
                self.story.undo(self.rejected.pop(number))
                return

            events = [*self.story.events, self.done[number]]
            self.story.events = sorted(events, key=lambda one: one.number)

    def undo_everything(self) -> None:
        while self.done:
            self.undo()

        if self.is_merged:
            self.merge_or_split()

    def remember(self, number: int) -> None:
        self.done[number] = next(one for one in self.story.events if one.number == number)

    # --- What has to come out ---

    def newest_project(self) -> ProjectFile:
        """Each file was saved later than the ones before it."""
        rejected = {
            one.event.instead_of for one in self.story.events if isinstance(one.event, ProjectKept)
        }

        return [
            one.event.project
            for one in self.story.events
            if isinstance(one.event, FileJoined)
            and one.event.project is not None
            and one.event.file not in rejected
        ][-1]

    def expected_copies(self) -> tuple[int, int]:
        """Frames and rails by D10, "Merge and split", worked out apart from the rule itself."""
        rejected = {
            one.event.instead_of for one in self.story.events if isinstance(one.event, ProjectKept)
        }
        in_file = (0, 0)
        is_merged = False
        # The numbers that were set, in their order: for "a", for "b" or for "both" while merged.
        numbers: list[tuple[str, int]] = []

        def now() -> tuple[int, int]:
            frames, rails = in_file

            for part, number in numbers:
                if part == "a":
                    frames = number
                elif part == "b":
                    rails = number
                elif frames * number % (frames + rails) == 0:
                    share = Fraction(number, frames + rails)
                    frames, rails = int(frames * share), int(rails * share)
                elif is_merged:
                    # Only the sum counts then.
                    frames, rails = number, 0

            return frames, rails

        for one in self.story.events:
            event = one.event

            if isinstance(event, PartsLinked) and "b1" in event.parts:
                is_merged = event.parts["b1"] == "a"
            elif isinstance(event, FileJoined) and event.project and event.file not in rejected:
                copies = of_revision(event.project.facts.objects or ())
                in_file = (copies["a1"], copies["b1"])
                numbers = [] if event.is_whole_project else numbers
            elif isinstance(event, PlateChanged) and is_merged:
                numbers = [*(one for one in numbers if one[0] != "both")]
                numbers.append(("both", event.copies["a"]))
            elif isinstance(event, PlateChanged):
                [(part, number)] = event.copies.items()
                frames, rails = now()
                other = ("b", rails) if part == "a" else ("a", frames)
                was_shared = any(one[0] == "both" for one in numbers) and self.is_shared(
                    in_file, numbers
                )
                kept = [other] if was_shared else [one for one in numbers if one[0] == other[0]]
                numbers = [*kept, (part, number)]

        return now()

    @staticmethod
    def is_shared(in_file: tuple[int, int], numbers: list[tuple[str, int]]) -> bool:
        """Whether the last number for both parts can be shared out."""
        copies = dict(zip("ab", in_file, strict=True))

        for part, number in numbers:
            if part == "both":
                return copies["a"] * number % sum(copies.values()) == 0

            copies[part] = number

        return False

    def has_copies_set(self) -> bool:
        return any(isinstance(one.event, PlateChanged) for one in self.story.events)

    def copies_in_project(self) -> dict[str | None, int]:
        objects = self.newest_project().facts.objects or ()
        named = [replace(one, revision="c1") if one.name == "lid" else one for one in objects]

        return of_revision(tuple(one for one in named if one.revision != "c1" or self.is_linked))


def small_frames(plate: PlateFacts) -> Fraction | None:
    """The share of the frames that is at 50 %. None: the plate doesn't say how they lie."""
    placements = [
        place for one in plate.objects or () if one.revision == "a1" for place in one.placements
    ]

    if not placements or any(one.scale is None for one in placements):
        return None

    small = sum(one.copies for one in placements if one.scale != FULL_SIZE)

    return Fraction(small, sum(one.copies for one in placements))


@pytest.mark.parametrize("is_one_shape", [False, True])
@pytest.mark.parametrize("seed", range(20))
def test_copies_around_a_merge_in_any_order(seed: int, is_one_shape: bool) -> None:
    """Set before it, after it and more than once, with its undo and with the undo of that."""
    plate = RandomStory(seed, is_one_shape=is_one_shape)
    plate.possible += [plate.set_copies, plate.merge_or_split] * 2
    acts = []

    for act in plate.acts():
        acts.append(act)
        story = plate.story
        events = list(story.events)
        was_merged = plate.is_merged

        for name, verdict in story.state.verdicts.items():
            objects = story.state.sets[name].figures.made_for.objects or ()
            made_for = of_revision(tuple(one for one in objects if one.revision))

            if verdict.state is CURRENT:
                assert sum(made_for.values()) == sum(copies_in(story).values()), (name, acts)

        # Merging and parting at every step takes long.
        if len(acts) % 4:
            continue

        if not was_merged:
            plate.merge_or_split()

        merged = copies_in(story)
        assert merged["a1"] == sum(plate.expected_copies()), acts
        story.typed("merged")

        plate.merge_or_split()
        contents = copies_in(story)
        assert (contents["a1"], contents["b1"]) == plate.expected_copies(), acts
        is_same = is_one_shape and sum(contents.values()) == sum(merged.values())
        assert (story.of("merged") is CURRENT) == is_same, acts

        plate.merge_or_split()
        assert copies_in(story) == merged, acts
        assert story.of("merged") is CURRENT, acts

        # Only looked at; the story goes on from where it was.
        story.events = events
        plate.is_merged = was_merged

    plate.undo_everything()
    assert plate.seen() == plate.start, acts


@pytest.mark.parametrize("seed", range(60))
def test_any_order_of_changes_and_undos(seed: int) -> None:
    plate = RandomStory(seed)
    acts = []

    for act in plate.acts():
        acts.append(act)
        state = plate.story.state
        contents = of_revision(state.contents)
        objects = [one for one in state.now().facts.objects or () if one.revision]
        assert of_revision(tuple(objects)) == contents, acts

        # Merged parts have no project of their own.
        if not plate.is_merged:
            newest = plate.newest_project()
            assert plate.story.project_file == newest.file, acts
            assert (contents["a1"], contents["b1"]) == plate.expected_copies(), acts

            if not plate.has_copies_set():
                assert contents == plate.copies_in_project(), acts

        for name, verdict in state.verdicts.items():
            made_for = state.sets[name].figures.made_for
            linked = tuple(one for one in made_for.objects or () if one.revision)

            if verdict.state is CURRENT:
                assert of_revision(linked) == contents, (name, acts)

                if not plate.is_merged:
                    share = small_frames(made_for)
                    assert share in (None, small_frames(newest.facts)), (name, acts)

    plate.undo_everything()
    assert plate.seen() == plate.start, acts

    # The figures of a file that lost can still be for this plate, and newer.
    if not plate.rejected:
        assert plate.story.in_use == ("start", CURRENT), acts
