"""Shared helpers for the tests of the figures rule: hand-made facts, no database and no clock.

A ``PlateStory`` is one plate and what happens to it. Dates are days of January 2026.
"""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from filamentry.imports.figures.events import (
    ContentsSet,
    Event,
    FiguresChosen,
    FiguresConfirmed,
    FiguresTyped,
    FileGone,
    FileJoined,
    Numbered,
    PartsLinked,
    PlateChanged,
    ProjectAnswered,
    RevisionInUse,
    ShapeAnswered,
    ShapeGiven,
)
from filamentry.imports.figures.facts import (
    NONE,
    FigureSet,
    Filament,
    Line,
    Moment,
    Origin,
    Placement,
    PlateFacts,
    PlateFilament,
    PlateObject,
    ShapeAnswer,
)
from filamentry.imports.figures.fold import fold, recorded
from filamentry.imports.figures.place import Place
from filamentry.imports.figures.plate_state import PlateState
from filamentry.imports.figures.state import State, Verdict
from filamentry.imports.figures.which_project import Gone, ProjectFile

# One value for each of the rows that are print settings of the plate.
SETTINGS = {
    "printer": "demo fdm",
    "nozzle": "0.4",
    "layer_height": "0.2",
    "first_layer_height": "0.2",
    "height_ranges": NONE,
    "walls": "3",
    "top_layers": "4",
    "bottom_layers": "3",
    "infill": "15",
    "infill_pattern": "grid",
    "supports": "off",
    "brim": "no_brim",
    "raft_layers": "0",
    "speed_outer_wall": "60",
    "speed_inner_wall": "90",
    "speed_infill": "100",
    "speed_solid_infill": "100",
    "speed_top": "80",
    "speed_first_layer": "30",
    "speed_first_layer_infill": "50",
    "speed_travel": "200",
    "line_width": "0.42",
    "line_width_outer_wall": "0.42",
    "line_width_inner_wall": "0.45",
    "line_width_infill": "0.45",
    "line_width_solid_infill": "0.42",
    "line_width_top": "0.42",
    "line_width_first_layer": "0.5",
    "line_width_support": "0.42",
    "flow": "1",
    "ironing": "no ironing",
    "prime_tower": "off",
    "print_order": "by layer",
}
FILAMENT_SETTINGS = {"flow": "0.95", "volume_speed": "16"}


def on(day: int, hour: int | None = 12) -> Moment:
    """A day in January; ``hour`` None is a file that only names the day."""
    at = None if hour is None else datetime(2026, 1, day, hour, tzinfo=UTC)

    return Moment(date(2026, 1, day), at)


def black(material: str = "PETG", colour: str = "Black") -> PlateFilament:
    return PlateFilament(material, colour, 1, FILAMENT_SETTINGS)


def thing(
    shape: str | None = "round",
    revision: str | None = "a1",
    part: str | None = "a",
    copies: int = 1,
    **details: Any,
) -> PlateObject:
    """An object as a 3MF describes it."""
    known: dict[str, Any] = {
        "painted_supports": NONE,
        "painted_colours": NONE,
        "height_profile": NONE,
        "settings": {},
    }
    down = (Decimal(0), Decimal(0), Decimal(-1))

    return PlateObject(
        placements=(Placement(copies, down=down, placed_shape=shape),),
        shape=shape,
        part=part,
        revision=revision,
        name=part,
        **(known | details),
    )


def stl(shape: str | None = "round", revision: str = "a1", part: str = "a") -> PlateObject:
    """An object as an STL describes it: 100 %, and its side isn't known."""
    return PlateObject((Placement(placed_shape=shape),), shape, part=part, revision=revision)


def facts(
    *objects: PlateObject,
    filament: PlateFilament | None = None,
    without: tuple[str, ...] = (),
    **settings: str,
) -> PlateFacts:
    """What a 3MF says about a plate, with all 26 rows named except those left out."""
    named = {key: value for key, value in (SETTINGS | settings).items() if key not in without}

    return PlateFacts(
        objects=objects or (thing(),),
        filaments=(filament or black(),),
        settings=named,
        has_project=True,
    )


def notes(filament: PlateFilament | None = None, **settings: str) -> PlateFacts:
    """What the notes of a .gcode say: only these settings, its material and its colour."""
    return PlateFacts(filaments=(filament or replace(black(), settings={}),), settings=settings)


def lines(grams: str | None, filament: PlateFilament | None = None) -> tuple[Line, ...]:
    used = filament or black()

    return (Line(1, None if grams is None else Decimal(grams), used.material, used.colour),)


class PlateStory:
    """A plate with its events. ``undo`` leaves one out and works everything out again."""

    def __init__(self, shape: str | None = "round", *, is_project: bool = True) -> None:
        self.events: list[Numbered] = []
        self.last_number = 0
        self.folded: tuple[list[Numbered], PlateState] | None = None
        self.add(ContentsSet((PlateObject(part="a", revision="a1", name="a"),), on(1)))
        # An own file gave the revision its shape, on a day before all of the chains.
        self.has_shape = shape is not None

        if shape is not None and not is_project:
            self.shape("a1", shape, "first.stl", day=1)

    def add(self, event: Event) -> int:
        # An event that was undone keeps its number.
        self.last_number += 1
        self.events.append(Numbered(self.last_number, recorded(self.state, event)))

        return self.last_number

    def undo(self, number: int) -> None:
        self.events = [entry for entry in self.events if entry.number != number]

    @property
    def state(self) -> PlateState:
        # Tests look at it many times between two events.
        if self.folded is None or self.folded[0] != self.events:
            self.folded = (list(self.events), fold(self.events))

        return self.folded[1]

    # --- What happens -----------------------------------------------------------------------------

    def shape(
        self,
        revision: str,
        shape: str | None,
        file: str,
        *,
        day: int = 10,
        drop: str | None = None,
        part: str = "a",
        dated: bool = False,
        entry: PlateObject | None = None,
    ) -> int:
        given = entry or stl(shape, revision, part)

        return self.add(ShapeGiven(revision, part, (given,), file, on(day), drop, dated))

    def project(
        self,
        file: str,
        plate: PlateFacts | None = None,
        *,
        saved: Moment | None = None,
        grams: str | None = None,
        drop: str | None = None,
        whole: bool = True,
        again: bool = True,
        gives_shape: bool = True,
        day: int = 10,
        filaments: tuple[Filament, ...] | None = None,
        minutes: int = 60,
    ) -> int:
        """A 3MF that isn't a sliced file joins the plate."""
        plate = plate or facts()
        given = {one.revision: one for one in plate.objects or () if one.revision}

        for revision, entry in given.items():
            known = self.state.revisions.get(revision)

            if gives_shape and (known is None or known.current is None):
                self.shape(
                    revision,
                    None,
                    file,
                    day=day,
                    drop=drop,
                    part=entry.part or "a",
                    dated=saved is not None,
                    entry=entry,
                )

        content = f"content of {file}"
        plate = replace(plate, content=content)
        figures = None

        if grams is not None:
            figures = FigureSet(
                id=file,
                origin=Origin.PROJECT_3MF,
                made_for=plate,
                lines=lines(grams, (plate.filaments or (None,))[0]),
                duration_s=minutes * 60,
                file=file,
                drop=drop,
                for_filaments=filaments,
            )

        return self.add(
            FileJoined(
                file,
                ProjectFile(file, plate, saved, drop, grams is not None),
                figures,
                is_whole_project=whole,
                is_same_project_again=again,
            )
        )

    def sliced(
        self,
        file: str,
        plate: PlateFacts,
        *,
        grams: str = "20",
        sliced: Moment | None = None,
        drop: str | None = None,
        given_to: str | None = None,
        ticked: bool = False,
        minutes: int = 60,
        origin: Origin | None = None,
        two_colours: bool = False,
    ) -> int:
        """A .gcode, or a .gcode.3mf when ``plate`` has shapes or ``origin`` says so."""
        holds_shape = bool(plate.objects)
        guessed = Origin.SLICED_3MF if holds_shape else Origin.GCODE
        used = lines(grams, (plate.filaments or (None,))[0])

        if two_colours:
            used = (*used, Line(2, Decimal(5), "PETG", "White"))

        figures = FigureSet(
            id=file,
            origin=origin or guessed,
            made_for=plate,
            lines=used,
            duration_s=minutes * 60,
            holds_shape=holds_shape,
            file=file,
            sliced_at=sliced,
            drop=drop,
            given_to=frozenset({given_to} if given_to else ()),
            misses_waste=two_colours and not holds_shape,
        )

        return self.add(FileJoined(file, figures=figures, is_confirmed=ticked))

    def typed(self, name: str = "typed", grams: str = "9", minutes: int = 40) -> int:
        figures = FigureSet(
            id=name, origin=Origin.TYPED, lines=lines(grams), duration_s=minutes * 60
        )

        return self.add(FiguresTyped(figures))

    def tick(self, name: str) -> int:
        return self.add(FiguresConfirmed(name))

    def choose(self, name: str) -> int:
        return self.add(FiguresChosen(name))

    def use(self, revision: str, part: str = "a", *, day: int = 20) -> int:
        return self.add(RevisionInUse(part, revision, on(day)))

    def link_parts(self, parts: dict[str, str], *, merged: str | None = None) -> int:
        """The library says which part each of these revisions is now, as the app tells a plate."""
        merged_parts = frozenset({merged} if merged else ())
        split_off = self.state.parts.split_off(parts, merged_parts)

        return self.add(PartsLinked(parts, split_off, merged=merged_parts))

    def change(self, *, day: int = 20, **details: Any) -> int:
        return self.add(PlateChanged(on(day), **details))

    def colour(self, colour: str, material: str = "PETG", *, day: int = 20) -> int:
        return self.change(day=day, filaments=(Filament(material, colour),))

    def answer(self, file: str, *, new: bool) -> int:
        return self.add(ProjectAnswered(file, new))

    def shape_answer(self, name: str, answer: ShapeAnswer) -> int:
        return self.add(ShapeAnswered(name, answer))

    def gone(self, file: str, how: Gone) -> int:
        return self.add(FileGone(file, how))

    # --- How it stands ----------------------------------------------------------------------------

    def verdict(self, name: str) -> Verdict:
        return self.state.verdict(name)

    def of(self, name: str) -> State:
        return self.verdict(name).state

    def place(self, name: str) -> Place:
        return self.state.sets[name].place

    @property
    def in_use(self) -> tuple[str | None, State | None]:
        """Which figures the plate has, and their state."""
        state = self.state
        entry = state.in_use()

        return (None, None) if entry is None else (entry.figures.id, self.of(entry.figures.id))

    @property
    def project_file(self) -> str | None:
        here = self.state.project

        return here.file.file if here else None

    @property
    def asks_about(self) -> list[str]:
        return [question.new.file for question in self.state.questions]

    def rows(self, name: str) -> list[str]:
        return [one.row.code for one in self.verdict(name).differences]
