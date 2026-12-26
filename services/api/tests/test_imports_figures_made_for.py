"""Figures keep what they were made for, whatever is undone or put back later, on the rule alone.

E4, E5 and E20 of docs/design/D3.md: the plate as it is now is compared with the plate as it was
when the figures were typed or ticked.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from random import Random

import pytest

from filamentry.imports.figures.events import FiguresTyped, Numbered
from filamentry.imports.figures.facts import (
    FigureSet,
    Origin,
    PlateFacts,
    PlateFilament,
    PlateObject,
)
from filamentry.imports.figures.facts import ShapeAnswer as Answer
from filamentry.imports.figures.state import State
from tests.test_imports_figures_support import PlateStory, black, facts, lines, notes, on, thing

CURRENT = State.CURRENT
OLD = State.OLD

# --- Helpers --------------------------------------------------------------------------------------


# A .gcode that leaves it to the plate which colour it has.
NOTES = notes(PlateFilament("PETG", None, 1))


def typed(story: PlateStory) -> None:
    story.typed("figures", grams="160")


def ticked_with_the_file(story: PlateStory) -> None:
    story.sliced("figures", NOTES, grams="160", ticked=True)


def ticked_later(story: PlateStory) -> None:
    story.sliced("figures", NOTES, grams="160")
    story.tick("figures")


FIGURES = [typed, ticked_with_the_file, ticked_later]
type Enter = Callable[[PlateStory], None]
each_kind = pytest.mark.parametrize("enter", FIGURES, ids=lambda one: one.__name__)


def put_back(story: PlateStory, taken: Numbered) -> None:
    story.events = sorted([*story.events, taken], key=lambda one: one.number)


def take_back(story: PlateStory, number: int) -> Numbered:
    taken = next(one for one in story.events if one.number == number)
    story.undo(number)

    return taken


def with_project(plate: PlateFacts | None = None) -> PlateStory:
    story = PlateStory(None)
    story.project("start", plate or facts(infill="15"), saved=on(1))

    return story


def rail(shape: str) -> PlateObject:
    return thing(shape, "b1", "b", copies=3)


# --- One change before the figures ----------------------------------------------------------------


def set_copies(story: PlateStory) -> int:
    return story.change(copies={"a": 8})


def another_colour(story: PlateStory) -> int:
    return story.colour("White")


def another_nozzle(story: PlateStory) -> int:
    return story.change(settings={"nozzle": "0.6"})


def another_project(story: PlateStory) -> int:
    return story.project("newer", facts(infill="25"), saved=on(5))


def another_revision(story: PlateStory) -> int:
    story.shape("a2", "square", "a2.stl")

    return story.use("a2")


@each_kind
@pytest.mark.parametrize(
    "change", [set_copies, another_colour, another_nozzle, another_project, another_revision]
)
def test_undoing_and_putting_back_a_change_from_before_the_figures(
    enter: Enter, change: Callable[[PlateStory], int]
) -> None:
    story = with_project()
    number = change(story)
    enter(story)
    assert story.of("figures") is CURRENT

    taken = take_back(story, number)
    assert story.of("figures") is not CURRENT

    put_back(story, taken)
    assert story.of("figures") is CURRENT


@each_kind
def test_copies_changed_twice_and_undone_out_of_order(enter: Enter) -> None:
    story = with_project()
    first = story.change(copies={"a": 8})
    enter(story)
    second = story.change(copies={"a": 5})
    assert story.of("figures") is OLD

    taken = take_back(story, first)
    assert story.of("figures") is OLD

    story.undo(second)
    assert story.of("figures") is OLD

    put_back(story, taken)
    assert story.of("figures") is CURRENT


@each_kind
def test_undoing_a_slice_from_before_the_figures_changes_nothing_for_them(enter: Enter) -> None:
    story = with_project()
    number = story.sliced("slice", facts(infill="15"), grams="20")
    enter(story)
    story.undo(number)

    assert story.of("figures") is CURRENT


@each_kind
@pytest.mark.parametrize(("shape", "expected"), [("round", CURRENT), ("square", OLD)])
def test_undoing_and_putting_back_a_merge(enter: Enter, shape: str, expected: State) -> None:
    story = with_project(facts(thing(), rail(shape)))
    story.link_parts({"b1": "a"}, merged="b")
    story.use("a1")
    enter(story)
    assert story.of("figures") is CURRENT

    story.link_parts({"b1": "b"})
    story.use("b1", "b")
    assert story.of("figures") is expected

    story.link_parts({"b1": "a"}, merged="b")
    story.use("a1")
    assert story.of("figures") is CURRENT


@each_kind
@pytest.mark.parametrize("split_off", ["a1", "a2"])
def test_undoing_and_putting_back_a_split(enter: Enter, split_off: str) -> None:
    story = with_project()
    copies = story.change(copies={"a": 8})
    story.shape("a2", "square", "a2.stl")
    story.link_parts({split_off: "new"})
    enter(story)

    story.link_parts({split_off: "a"})
    assert story.of("figures") is CURRENT

    story.link_parts({split_off: "new"})
    assert story.of("figures") is CURRENT

    story.undo(copies)
    assert story.of("figures") is OLD


# --- What was never known -------------------------------------------------------------------------


def test_a_colour_that_was_filled_in_stays_the_one_of_the_figures() -> None:
    unnamed = replace(facts(), filaments=(replace(black(), colour=None),))
    story = with_project(unnamed)
    story.sliced("figures", unnamed)
    white = story.colour("White")
    assert story.of("figures") is CURRENT

    story.colour("Black")
    assert story.of("figures") is OLD

    # Black is no longer the first colour that was named, but these figures were for white.
    taken = take_back(story, white)
    assert story.of("figures") is not CURRENT

    put_back(story, taken)
    assert story.of("figures") is OLD


def test_yes_is_about_the_shape_of_that_moment() -> None:
    story = PlateStory(None)
    story.typed("figures")
    story.shape("a1", "round", "round.stl")
    square = story.shape("a1", "square", "square.stl")
    story.shape_answer("figures", Answer.YES)
    assert story.of("figures") is CURRENT

    taken = take_back(story, square)
    assert story.of("figures") is OLD

    put_back(story, taken)
    assert story.of("figures") is CURRENT


@pytest.mark.parametrize("change", [set_copies, another_colour, another_nozzle])
def test_a_plate_without_a_project_keeps_no_figures_for_what_was_undone(
    change: Callable[[PlateStory], int],
) -> None:
    story = PlateStory(is_project=False)
    number = change(story)
    story.typed("figures")
    assert story.of("figures") is CURRENT

    taken = take_back(story, number)
    assert story.of("figures") is not CURRENT

    put_back(story, taken)
    assert story.of("figures") is CURRENT


# --- Any order ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Plate:
    """What is compared here. ``colour`` None: nobody named it."""

    copies: tuple[tuple[str | None, int], ...]
    # None: merged parts with other shapes have no project of their own.
    infill: str | None
    nozzle: str | None
    colour: str | None


def plate_of(story: PlateStory) -> Plate:
    now = story.state.now().facts
    copies = tuple(sorted((one.revision, one.copies) for one in story.state.contents))
    [filament] = now.filaments or (PlateFilament(),)

    return Plate(copies, now.settings.get("infill"), now.settings.get("nozzle"), filament.colour)


class RandomFigures:
    """Figures at any moment, between changes that are undone and put back in any order."""

    def __init__(self, seed: int) -> None:
        self.random = Random(seed)  # noqa: S311 - only the order of a test
        self.colour = self.random.choice(["Black", None])
        self.story = with_project(self.plate(1, "15"))
        self.is_merged = False
        self.done: dict[int, Numbered] = {}
        self.taken: dict[int, Numbered] = {}
        # Per set of figures, when it was typed or ticked, and the plate then.
        self.made_for: dict[str, tuple[int, Plate]] = {}
        # The changes that named a nozzle or a colour while the plate had none.
        self.named_first: list[tuple[int, Plate, dict[str, str]]] = []

    def plate(self, copies: int, infill: str) -> PlateFacts:
        rails = thing("square", "b1", "b", copies=2)
        filament = replace(black(), colour=self.colour)

        return facts(thing(copies=copies), rails, filament=filament, infill=infill)

    def act(self) -> str:
        acts: list[Callable[[], None]] = [
            self.copies,
            self.nozzle,
            self.name_colour,
            self.project,
            self.merge_or_part,
            self.type_figures,
            self.tick_figures,
            self.undo,
            self.undo,
            self.put_back,
        ]
        chosen = self.random.choice(acts)
        chosen()

        return chosen.__name__

    def remember(self, number: int) -> None:
        self.done[number] = next(one for one in self.story.events if one.number == number)

    def copies(self) -> None:
        part = "a" if self.is_merged else self.random.choice("ab")
        self.remember(self.story.change(copies={part: self.random.randint(1, 4)}))

    def nozzle(self) -> None:
        nozzle = self.random.choice(["0.4", "0.6"])
        before = plate_of(self.story)
        number = self.story.change(settings={"nozzle": nozzle})
        self.remember(number)

        if before.nozzle is None:
            self.named_first.append((number, before, {"nozzle": nozzle}))

    def name_colour(self) -> None:
        colour = self.random.choice(["Black", "White"])
        before = plate_of(self.story)
        number = self.story.colour(colour)
        self.remember(number)

        if before.colour is None:
            self.named_first.append((number, before, {"colour": colour}))

    def plate_of_figures(self, name: str) -> Plate:
        """The plate that they were typed or ticked for. The first name for what nobody knew isn't
        a change but is filled in, as long as that stands (E11)."""
        number, plate = self.made_for[name]

        for event, before, named in self.named_first:
            # A plate with a project has a filament without a name, and one without has none.
            is_alike = (before.infill is None) == (plate.infill is None)

            if event > number and event in self.done and is_alike:
                plate = replace(
                    plate,
                    colour=plate.colour or named.get("colour"),
                    nozzle=plate.nozzle or named.get("nozzle"),
                )

        return plate

    def project(self) -> None:
        name = f"project {self.story.last_number}"
        plate = self.plate(self.random.randint(1, 3), self.random.choice(["15", "25"]))
        day = 2 + self.story.last_number % 28
        number = self.story.project(name, plate, saved=on(day), whole=self.random.random() < 0.5)
        self.remember(number)
        self.tell_parts()

    def merge_or_part(self) -> None:
        self.is_merged = not self.is_merged
        self.tell_parts()

    def tell_parts(self) -> None:
        if self.is_merged:
            self.story.link_parts({"b1": "a"}, merged="b")
            self.story.use("a1")
        else:
            self.story.link_parts({"b1": "b"})
            self.story.use("b1", "b")

    def type_figures(self) -> None:
        name = f"typed {self.story.last_number}"
        # Lines without a colour, so that only the plate says it.
        named = lines(str(self.story.last_number), PlateFilament("PETG", None, 1))
        figures = FigureSet(id=name, origin=Origin.TYPED, lines=named, duration_s=3600)
        number = self.story.add(FiguresTyped(figures))
        self.made_for[name] = (number, plate_of(self.story))

    def tick_figures(self) -> None:
        name = f"gcode {self.story.last_number}"
        grams = str(self.story.last_number)
        number = self.story.sliced(name, NOTES, grams=grams, ticked=True)
        self.made_for[name] = (number, plate_of(self.story))

    def undo(self) -> None:
        if self.done:
            number = self.random.choice(list(self.done))
            self.taken[number] = self.done.pop(number)
            self.story.undo(number)

    def put_back(self) -> None:
        if self.taken:
            number = self.random.choice(list(self.taken))
            self.done[number] = self.taken.pop(number)
            put_back(self.story, self.done[number])


@pytest.mark.parametrize("seed", range(60))
def test_figures_only_count_for_the_plate_they_were_made_for(seed: int) -> None:
    plate = RandomFigures(seed)
    acts = []

    for _ in range(16):
        acts.append(plate.act())
        now = plate_of(plate.story)

        for name in plate.made_for:
            if plate.story.of(name) is CURRENT:
                assert plate.plate_of_figures(name) == now, (name, acts)
