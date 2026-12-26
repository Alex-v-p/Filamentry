"""The events that change the plate: its parts, their shapes, its project and its settings."""

from collections.abc import Mapping
from dataclasses import replace

from filamentry.imports.figures.by_date import ChangeHere, ShapeSource
from filamentry.imports.figures.compare import compare, pair_filaments
from filamentry.imports.figures.events import (
    ContentsSet,
    PlateChanged,
    RevisionInUse,
    ShapeGiven,
    UnitChanged,
)
from filamentry.imports.figures.facts import (
    FigureSet,
    Moment,
    Origin,
    Placement,
    PlateFacts,
    PlateFilament,
    PlateObject,
)
from filamentry.imports.figures.fill_in import (
    contents_filled_in,
    fill_in,
    in_all_facts,
    in_all_figures,
    link_objects,
)
from filamentry.imports.figures.plate_state import (
    Changes,
    PlateState,
    RevisionShape,
    RevisionShapes,
    as_contents,
)

type Applied = tuple[PlateState, str | None]


# --- Shapes of a revision -------------------------------------------------------------------------


def shape_given(state: PlateState, event: ShapeGiven, number: int) -> Applied:
    before = state.revisions.get(event.revision, RevisionShapes(event.part))
    before = replace(before, given=before.given | {event.key})
    state = replace(state, part_of={**state.part_of, event.revision: event.part})
    source = ShapeSource(event.file, event.added_at, event.drop, event.has_save_date)

    if event.is_accepted_beside:
        shapes = {one.shape for one in event.shapes if one.shape}
        after = replace(before, accepted=before.accepted | shapes)

        return _with_shapes(state, event.revision, after), None

    current = before.current

    if current is not None and all(current.holds(one, before.accepted) for one in event.shapes):
        # The same shape again (E13): it only counts as one more file that has it.
        same = replace(current, files=current.files | {event.file})
        after = replace(before, known=(*before.known[:-1], same), is_file_gone=False)

        return _with_shapes(state, event.revision, after), None

    new = RevisionShape(event.shapes, frozenset({event.file}), source)
    after = replace(before, known=(*before.known, new), is_file_gone=False)
    changed = _with_shapes(state, event.revision, after)

    # A plate that had no shape keeps its project; one with a shape has none for the new one.
    return (_projects_moved_along(state, changed) if current is None else changed), None


def _with_shapes(state: PlateState, revision: str, shapes: RevisionShapes) -> PlateState:
    return replace(state, revisions={**state.revisions, revision: shapes})


def _projects_moved_along(before: PlateState, after: PlateState) -> PlateState:
    """The project and the open questions of the plate now, under its new combination."""
    old = before.combination(before.contents)
    new = after.combination(after.contents)

    if old == new:
        return after

    if after.project_at(new) is not None:
        return after

    projects = tuple(
        replace(one, combination=new) if one.combination == old else one for one in after.projects
    )
    questions = tuple(
        replace(one, combination=new) if one.combination == old else one for one in after.questions
    )

    return replace(after, projects=projects, questions=questions)


def unit_changed(state: PlateState, event: UnitChanged, number: int) -> Applied:
    shapes = state.revisions.get(event.revision)

    if shapes is None or shapes.current is None:
        return state, None

    old = shapes.current
    new = replace(old, shapes=event.shapes)
    changed = _with_shapes(state, event.revision, replace(shapes, known=(*shapes.known[:-1], new)))
    renamed = {
        one.shape: other
        for one, other in zip(old.shapes, event.shapes, strict=False)
        if one.shape is not None
    }

    def in_new_unit(facts: PlateFacts) -> PlateFacts:
        if facts.objects is None:
            return facts

        objects = tuple(
            replace(one, shape=renamed[one.shape].shape, placements=_placed_like(one, renamed))
            if one.shape in renamed
            else one
            for one in facts.objects
        )

        return replace(facts, objects=objects)

    # Typed figures, a last print and files without a shape were never about the unit.
    moved = in_all_figures(
        _projects_moved_along(state, changed),
        in_new_unit,
        only=lambda one: not one.holds_shape or one.origin in (Origin.TYPED, Origin.LAST_PRINT),
    )

    return moved, None


def _placed_like(entry: PlateObject, renamed: Mapping[str, PlateObject]) -> tuple[Placement, ...]:
    new = renamed[entry.shape].placements if entry.shape else ()

    return (replace(new[0], copies=entry.copies),) if new else entry.placements


# --- What is on the plate -------------------------------------------------------------------------


def contents_set(state: PlateState, event: ContentsSet, number: int) -> Applied:
    parts = {
        one.revision: one.part
        for one in (*event.objects, *event.links)
        if one.revision and one.part
    }
    contents = as_contents(event.objects)

    if event.is_entered:
        changes = _without_copies_of(state.changes, event)
    else:
        contents, changes = _with_copies_set_here(state, contents)

    changed = replace(
        state,
        changes=changes,
        contents=contents,
        # Parts can be merged or split, and then a revision belongs to another part.
        revisions={
            revision: replace(shapes, part=parts.get(revision, shapes.part))
            for revision, shapes in state.revisions.items()
        },
        part_of={**state.part_of, **parts},
    )

    if event.is_change:
        return _logged(state, changed, event.at), None

    # The parts were linked, or are known now: that fills in both sides.
    linked = in_all_facts(changed, link_objects(event.links or event.objects))

    if not state.contents:
        now = linked.now().facts
        linked = contents_filled_in(linked, now, with_shapes=event.is_entered)

    return _projects_moved_along(state, linked), None


def _without_copies_of(changes: Changes, event: ContentsSet) -> Changes:
    """What was set earlier makes way for the number that the owner enters now."""
    entered = {one.part for one in event.objects}
    copies = {part: number for part, number in changes.copies.items() if part not in entered}

    return replace(changes, copies=copies)


def _with_copies_set_here(
    state: PlateState, contents: tuple[PlateObject, ...]
) -> tuple[tuple[PlateObject, ...], Changes]:
    """The copies that the owner set stay, whatever the objects of a file add up to.

    They were set for a part as it was then. After merging or splitting, its pieces belong to
    another part, and the number goes along with them.
    """
    copies = state.changes.copies
    part_before = {one.revision: one.part for one in state.contents}
    pieces_of: dict[str | None, list[PlateObject]] = {}

    for one in contents:
        pieces_of.setdefault(part_before.get(one.revision, one.part), []).append(one)

    kept: list[PlateObject] = []
    parts_set_here: set[str | None] = set()

    for part, pieces in pieces_of.items():
        if part is not None and part in copies:
            pieces = _together(pieces, copies[part])
            parts_set_here |= {one.part for one in pieces}

        kept += pieces

    # A part that isn't on the plate at the moment keeps its number.
    new_copies = {part: number for part, number in copies.items() if part not in pieces_of}
    new_copies |= {
        part: sum(one.copies for one in kept if one.part == part)
        for part in parts_set_here
        if part is not None
    }

    return tuple(kept), replace(state.changes, copies=new_copies)


def _together(pieces: list[PlateObject], copies: int) -> list[PlateObject]:
    """Several revisions of one part share its number: they become the one in use anyway."""
    if sum(one.copies for one in pieces) == copies:
        return pieces

    return [replace(pieces[0], placements=(Placement(copies),))]


def revision_in_use(state: PlateState, event: RevisionInUse, number: int) -> Applied:
    # After merging parts two entries can become the same one, with the copies of both.
    contents = as_contents(
        [
            replace(one, revision=event.revision) if one.part == event.part else one
            for one in state.contents
        ]
    )

    if contents == state.contents:
        return state, None

    part_of = {**state.part_of, event.revision: event.part}
    changed = replace(state, contents=contents, part_of=part_of)

    return _logged(state, changed, event.at, frozenset({event.revision}), event.drop), None


def _logged(
    before: PlateState,
    after: PlateState,
    at: Moment,
    revisions: frozenset[str] = frozenset(),
    drop: str | None = None,
) -> PlateState:
    change = ChangeHere(at, before.now().facts, after.now().facts, revisions, drop)

    return replace(after, change_log=(*after.change_log, change))


def plate_changed(state: PlateState, event: PlateChanged, number: int) -> Applied:
    old = state.changes
    changes = Changes(
        filaments=event.filaments if event.filaments is not None else old.filaments,
        settings={**old.settings, **event.settings},
        copies={**old.copies, **event.copies},
    )
    contents = tuple(
        replace(one, placements=(replace(one.placements[0], copies=event.copies[one.part]),))
        if one.part and one.part in event.copies and one.placements
        else one
        for one in state.contents
    )
    before = state.now().facts
    changed = replace(state, changes=changes, contents=contents, replaced=())
    after = changed.now().facts

    # What was never known isn't changed but filled in, on both sides (E11).
    changed = in_all_figures(
        changed,
        lambda facts: fill_in(facts, before, after),
        only=lambda one: not _names_another_filament(one, after),
    )

    if compare(after, before).differences:
        return _logged(state, changed, event.at), None

    return changed, None


def _names_another_filament(figures: FigureSet, plate: PlateFacts) -> bool:
    """Their own lines say what they were made with, also when the plate never did."""
    named = [
        PlateFilament(one.material, one.colour, one.channel)
        for one in figures.lines
        if not one.not_used and one.grams != 0
    ]
    pairs, _, _ = pair_filaments(plate.filaments or (), named)

    return any(
        _is_another(on_plate.material, line.material) or _is_another(on_plate.colour, line.colour)
        for on_plate, line in pairs
    )


def _is_another(one: str | None, other: str | None) -> bool:
    return one is not None and other is not None and one.casefold() != other.casefold()
