"""Applies the events of a plate in their order: E1 to E23 of docs/design/D3.md.

The result is worked out from the events alone, so taking one back is leaving it out.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace

from filamentry.imports.figures import fold_figures, fold_plate, fold_project
from filamentry.imports.figures.events import (
    ContentsSet,
    Event,
    FiguresChosen,
    FiguresCompleted,
    FiguresConfirmed,
    FiguresTyped,
    FileGone,
    FileJoined,
    FileReadAgain,
    LastPrintRecorded,
    Numbered,
    PartsLinked,
    PlateChanged,
    ProjectAnswered,
    ProjectKept,
    RevisionInUse,
    ShapeAnswered,
    ShapeGiven,
    UnitChanged,
)
from filamentry.imports.figures.place import Placed, settle
from filamentry.imports.figures.plate_state import PlateState, SetState


def fold(events: Iterable[Numbered], state: PlateState | None = None) -> PlateState:
    """``state``: what earlier events added up to, to go on from there."""
    events = list(events)
    state = state or PlateState()
    # These count from the moment that the file joined, which was earlier.
    rejected = {entry.event.instead_of for entry in events if isinstance(entry.event, ProjectKept)}
    state = replace(state, rejected=state.rejected | rejected)

    for entry in events:
        state = _applied(state, entry.event, entry.number)

    return state


def apply(state: PlateState, event: Event, number: int) -> PlateState:
    """Something that happens now. ``fold`` is for what happened before."""
    return _applied(state, recorded(state, event), number)


def recorded(state: PlateState, event: Event) -> Event:
    """The event with the plate of this moment, for the ones that say what figures were made for.

    It is kept with the event, and never worked out again when something else is undone.
    """
    match event:
        case FiguresTyped(figures=figures, plate=None):
            return replace(event, plate=state.now(figures.given_to).facts)
        case FileJoined(is_confirmed=True, plate=None):
            return replace(event, plate=fold_figures.plate_when_joining(state, event))
        case FiguresConfirmed(plate=None) if entry := state.sets.get(event.figures):
            return replace(event, plate=state.plate_for(entry).facts)
        case ShapeAnswered(plate=None) if entry := state.sets.get(event.figures):
            view = state.view_for(entry)
            objects = view.objects_as_told(state.compared_with(entry)) or ()

            return replace(event, plate=state.plate_for(entry).facts, objects=objects)
        case PlateChanged(filled_in=None):
            after = _handled(state, event, 0)[0].now().facts

            return replace(event, filled_in=fold_plate.newly_known(state.now().facts, after))
        case ContentsSet(filled_in=None) | PartsLinked(filled_in=None) if not state.contents:
            now = _handled(state, event, 0)[0]

            return replace(event, filled_in=now.now().facts) if now.contents else event
        case _:
            return event


def _applied(state: PlateState, event: Event, number: int) -> PlateState:
    return _settled(*_handled(state, event, number))


def _handled(state: PlateState, event: Event, number: int) -> tuple[PlateState, str | None]:
    handler: Callable[..., tuple[PlateState, str | None]] = _HANDLERS[type(event)]

    return handler(state, event, number)


def _settled(state: PlateState, takes_over: str | None) -> PlateState:
    """The place of every set after this event, per filament."""
    groups: dict[object, list[Placed]] = {}

    for set_id, entry in state.sets.items():
        placed = Placed(
            entry.figures,
            state.verdict(set_id).state,
            entry.place,
            entry.chosen,
            state.waits_for_revision(entry.figures),
        )
        groups.setdefault(state.filament_key(entry.figures), []).append(placed)

    sets: dict[str, SetState] = dict(state.sets)

    for group in groups.values():
        for set_id, place in settle(group, takes_over=takes_over).items():
            sets[set_id] = replace(sets[set_id], place=place)

    choices = tuple(one for one in state.choices if _is_open(one.there, one.new, state, sets))

    return replace(state, sets=sets, choices=choices)


def _is_open(there: str, new: str, state: PlateState, sets: Mapping[str, SetState]) -> bool:
    """A choice between two sets lasts as long as both count."""
    return all(one in sets and state.verdict(one).state == "current" for one in (there, new))


_HANDLERS: Mapping[type, Callable[..., tuple[PlateState, str | None]]] = {
    ShapeGiven: fold_plate.shape_given,
    ContentsSet: fold_plate.contents_set,
    PartsLinked: fold_plate.parts_linked,
    RevisionInUse: fold_plate.revision_in_use,
    PlateChanged: fold_plate.plate_changed,
    ProjectAnswered: fold_project.project_answered,
    ProjectKept: fold_project.project_kept,
    UnitChanged: fold_plate.unit_changed,
    FileReadAgain: fold_project.file_read_again,
    FileGone: fold_project.file_gone,
    FileJoined: fold_figures.file_joined,
    FiguresTyped: fold_figures.figures_typed,
    LastPrintRecorded: fold_figures.last_print_recorded,
    FiguresConfirmed: fold_figures.figures_confirmed,
    FiguresChosen: fold_figures.figures_chosen,
    FiguresCompleted: fold_figures.figures_completed,
    ShapeAnswered: fold_figures.shape_answered,
}
