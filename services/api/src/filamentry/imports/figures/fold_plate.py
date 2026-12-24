"""The events that change the plate: its parts, their shapes, its project and its settings."""

from collections.abc import Mapping
from dataclasses import replace

from filamentry.imports.figures.by_date import ChangeHere, ShapeSource
from filamentry.imports.figures.compare import compare
from filamentry.imports.figures.events import (
    ContentsSet,
    PlateChanged,
    RevisionInUse,
    ShapeGiven,
    UnitChanged,
)
from filamentry.imports.figures.facts import (
    Moment,
    Origin,
    Placement,
    PlateFacts,
    PlateObject,
)
from filamentry.imports.figures.fill_in import (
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
    changed = replace(
        state,
        contents=_with_copies_set_here(as_contents(event.objects), state),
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

    return _projects_moved_along(state, linked), None


def _with_copies_set_here(
    contents: tuple[PlateObject, ...], state: PlateState
) -> tuple[PlateObject, ...]:
    copies = state.changes.copies

    return tuple(
        replace(one, placements=(Placement(copies[one.part]),))
        if one.part and one.part in copies
        else one
        for one in contents
    )


def revision_in_use(state: PlateState, event: RevisionInUse, number: int) -> Applied:
    contents = tuple(
        replace(one, revision=event.revision) if one.part == event.part else one
        for one in state.contents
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
    changed = in_all_figures(changed, lambda facts: fill_in(facts, before, after))

    if compare(after, before).differences:
        return _logged(state, changed, event.at), None

    return changed, None
