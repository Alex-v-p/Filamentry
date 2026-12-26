"""Contents, copies and links after an undo: worked out from what still stands, on the rule alone.

The library says which part a revision is, and undoes a merge itself. The plate is told about that,
and never gets a new number of copies with it.
"""

from collections import Counter
from collections.abc import Iterator
from dataclasses import replace
from random import Random

import pytest

from filamentry.imports.figures.events import (
    ContentsSet,
    FileJoined,
    Numbered,
    PartsLinked,
    ProjectKept,
    ShapeGiven,
)
from filamentry.imports.figures.facts import Placement, PlateFacts, PlateObject
from filamentry.imports.figures.state import State
from tests.test_imports_figures_support import PlateStory, facts, on, stl, thing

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
    story.add(PartsLinked({"b1": "a"}))
    story.use("a1")


def undo_merge(story: PlateStory) -> None:
    story.add(PartsLinked({"b1": "b"}))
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


@pytest.mark.parametrize("split_off", ["a1", "a2"])
def test_a_plate_prints_the_same_revision_when_a_part_is_split(split_off: str) -> None:
    story = PlateStory()
    story.project("a", facts(thing(copies=2)), saved=on(10), grams="20")
    story.change(copies={"a": 3})
    story.use("a2")
    story.add(PartsLinked({split_off: "new"}, frozenset({split_off})))
    story.use(split_off, "new")

    assert copies_in(story) == {"a2": 3}
    assert story.in_use == ("a", OLD)


def test_a_merge_that_is_undone_gives_back_the_revision_from_before() -> None:
    story = PlateStory()
    story.project("a", saved=on(10), grams="20")
    story.add(PartsLinked({"b1": "a"}))
    story.use("b1")
    assert (copies_in(story), story.of("a")) == ({"b1": 1}, OLD)

    story.add(PartsLinked({"b1": "b"}))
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


# --- Any order ------------------------------------------------------------------------------------


class RandomStory:
    """A plate to which anything happens. What is undone goes away as the app does it."""

    def __init__(self, seed: int) -> None:
        self.random = Random(seed)  # noqa: S311 - only the order of a test
        self.story = PlateStory(None)
        self.story.project("start", frame_and_rail(1, 3), saved=on(1), grams="20")
        self.files = 0
        self.is_merged = False
        self.is_linked = False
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

    def new_project(self) -> None:
        self.files += 1
        others = (self.lid(),) if self.random.random() < 0.5 else ()
        plate = frame_and_rail(
            self.random.randint(1, 3),
            self.random.randint(1, 3),
            *others,
            infill=self.random.choice(["15", "25"]),
        )
        self.remember(
            self.story.project(
                f"file {self.files}",
                plate,
                saved=on(1 + self.files),
                grams=str(20 + self.files),
                whole=self.random.random() < 0.5,
            )
        )
        # The file calls the parts what it did; the library knows better.
        self.tell_parts()

    def set_copies(self) -> None:
        part = "a" if self.is_merged else self.random.choice("ab")
        self.remember(self.story.change(copies={part: self.random.randint(1, 6)}))

    def type_figures(self) -> None:
        self.remember(self.story.typed(f"typed {self.story.last_number}"))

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
        if isinstance(undone.event, FileJoined) and self.random.random() < 0.5:
            self.rejected[number] = self.story.add(ProjectKept("start", undone.event.file))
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


@pytest.mark.parametrize("seed", range(40))
def test_any_order_of_changes_and_undos(seed: int) -> None:
    plate = RandomStory(seed)
    acts = []

    for act in plate.acts():
        acts.append(act)
        state = plate.story.state
        contents = of_revision(state.contents)
        objects = [one for one in state.now().facts.objects or () if one.revision]
        assert of_revision(tuple(objects)) == contents, acts

        for name, verdict in state.verdicts.items():
            made_for = state.sets[name].figures.made_for.objects or ()
            linked = tuple(one for one in made_for if one.revision)

            if verdict.state is CURRENT:
                assert of_revision(linked) == contents, (name, acts)

    plate.undo_everything()
    assert plate.seen() == plate.start, acts

    # The figures of a file that lost can still be for this plate, and newer.
    if not plate.rejected:
        assert plate.story.in_use == ("start", CURRENT), acts
