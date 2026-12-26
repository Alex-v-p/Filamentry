"""The events that change the plate: its parts, their shapes, its project and its settings."""

from collections.abc import Collection, Mapping
from dataclasses import replace

from filamentry.imports.figures.by_date import ChangeHere, ShapeSource
from filamentry.imports.figures.compare import compare, pair_filaments
from filamentry.imports.figures.contents import as_contents
from filamentry.imports.figures.events import (
    ContentsSet,
    PartsLinked,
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
    linked_to,
)
from filamentry.imports.figures.plate_state import (
    Combination,
    PlateState,
    ProjectHere,
    ProjectQuestion,
    RevisionShape,
    RevisionShapes,
    told,
)

type Applied = tuple[PlateState, str | None]


# --- Shapes of a revision -------------------------------------------------------------------------


def shape_given(state: PlateState, event: ShapeGiven, number: int) -> Applied:
    before = state.revisions.get(event.revision, RevisionShapes(event.part))
    before = replace(before, given=before.given | {event.key})
    state = replace(state, parts=state.parts.with_revisions({event.revision: event.part}))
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
    named = {one.revision: one.part for one in event.objects if one.revision and one.part}
    before = state

    if event.is_entered:
        # What was set earlier makes way for the number that the owner enters now.
        copies_set = state.parts.without_copies_of(state.told, frozenset(named.values()))
        state = replace(state, parts=replace(state.parts, copies_set=copies_set))

    known = with_parts(state, named)
    objects, merged = _as_pieces(known, event) if event.is_entered else (event.objects, {})
    changed = told(known, objects, is_other_file=False)
    in_use = {**changed.parts.in_use, **merged}
    changed = replace(changed, parts=replace(changed.parts, in_use=in_use))

    if event.is_entered:
        changed = _with_numbers_entered(changed, event)

    if event.is_change:
        return _logged(before, changed, event.at), None

    linked = in_all_facts(changed, linked_to(event.objects))
    linked = _projects_moved_along(before, linked)

    return _filled_in(linked, event), None


def _as_pieces(
    state: PlateState, event: ContentsSet
) -> tuple[tuple[PlateObject, ...], dict[str, str]]:
    """What was entered, with the pieces of merged parts still apart, and the revision that each of
    these parts prints. The number entered for them comes on top, as any other that is set here."""
    pieces = state.parts.merged_pieces(state.told)
    entered = {one.part: one.revision for one in event.objects}
    merged = {
        one.part: revision
        for one in pieces
        if one.part is not None and (revision := entered.get(one.part)) is not None
    }
    others = [one for one in event.objects if one.part not in merged]

    return (*others, *(one for one in pieces if one.part in merged)), merged


def _with_numbers_entered(state: PlateState, event: ContentsSet) -> PlateState:
    """Over the ones of a project, as any other number that is set here."""
    here = {one.part: one.copies for one in state.contents}
    entered = {one.part: one.copies for one in as_contents(event.objects)}
    differing = {
        part: copies
        for part, copies in entered.items()
        if part is not None and here.get(part, copies) != copies
    }

    return _with_copies(state, differing) if differing else state


def _with_copies(state: PlateState, copies: Mapping[str, int]) -> PlateState:
    copies_set = state.parts.with_copies_set(state.told, copies)

    return replace(state, parts=replace(state.parts, copies_set=copies_set))


def parts_linked(state: PlateState, event: PartsLinked, number: int) -> Applied:
    of_links = {one.revision: one.part for one in event.links if one.revision and one.part}
    parts_split = {state.part_of.get(one) for one in event.split_off}
    linked = with_parts(_as_printed_now(state, parts_split), {**of_links, **event.parts})
    made_by_split = {event.parts[one] for one in event.split_off}
    linked = replace(linked, parts=linked.parts.with_merged(event.merged, made_by_split))
    linked = in_all_facts(linked, linked_to(event.links, event.parts))
    linked = _projects_with_links(state, linked)

    return _filled_in(linked, event), None


def _as_printed_now(state: PlateState, parts: Collection[str | None]) -> PlateState:
    """The plate goes on printing the revisions that it has of these parts, whichever of them is
    split off."""
    now = [one for one in state.contents if one.part in parts]

    if not now:
        return state

    of_others = [
        one for one in state.told if state.part_of.get(one.revision or "", one.part) not in parts
    ]
    numbers = {part: copies for part, copies in state.changes.copies.items() if part in parts}
    state = _with_copies(state, numbers) if numbers else state

    return replace(state, told=(*of_others, *now))


def _projects_with_links(before: PlateState, after: PlateState) -> PlateState:
    """Each project under the combination that its own objects are by now.

    Not under that of the plate: merging parts can take a revision off the plate, and then the
    project isn't that of the revisions that are left.
    """
    on_plate = before.project
    moved: dict[Combination, Combination] = {}
    others = list(after.projects)

    for old, new in zip(before.projects, after.projects, strict=True):
        combination = _with_new_links(after, old, new)
        taken_by = after.project_at(combination)

        if combination == old.combination:
            continue

        if taken_by is not None:
            # The project of the plate became that in place of any earlier one.
            if old is not on_plate:
                continue

            others.remove(taken_by)

        moved[old.combination] = combination

    def place[Entry: (ProjectHere, ProjectQuestion)](one: Entry) -> Entry:
        return replace(one, combination=moved.get(one.combination, one.combination))

    return replace(
        after,
        projects=tuple(place(one) for one in others),
        questions=tuple(place(one) for one in after.questions),
    )


def _with_new_links(state: PlateState, old: ProjectHere, new: ProjectHere) -> Combination:
    revisions_then, revisions_now = (
        {one.revision for one in here.file.facts.objects or ()} for here in (old, new)
    )
    left = {one for one in old.combination if one[0] not in revisions_then - revisions_now}
    added = [one for one in new.file.facts.objects or () if one.revision not in revisions_then]

    return state.combination(tuple(added)) | left


def _filled_in(state: PlateState, event: ContentsSet | PartsLinked) -> PlateState:
    """What is on the plate is known for the first time: that fills in both sides."""
    if event.filled_in is None:
        return state

    is_entered = isinstance(event, ContentsSet) and event.is_entered

    return contents_filled_in(state, event.filled_in, with_shapes=is_entered)


def with_parts(state: PlateState, parts: Mapping[str, str]) -> PlateState:
    """The part of each of these revisions, which can be another one than before."""
    revisions = {
        revision: replace(shapes, part=parts.get(revision, shapes.part))
        for revision, shapes in state.revisions.items()
    }

    return replace(state, revisions=revisions, parts=state.parts.with_revisions(parts))


def revision_in_use(state: PlateState, event: RevisionInUse, number: int) -> Applied:
    known = with_parts(state, {event.revision: event.part})
    in_use = {**known.parts.in_use, event.part: event.revision}
    changed = replace(known, parts=replace(known.parts, in_use=in_use))

    if changed.contents == state.contents:
        return state, None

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


def newly_known(before: PlateFacts, after: PlateFacts) -> tuple[PlateFacts, PlateFacts] | None:
    """The settings and filaments of a plate, when a change names one that nobody knew."""
    is_new = (
        not after.settings.keys() <= before.settings.keys()
        or (bool(after.filaments) and not before.filaments)
        or any(one.material is None or one.colour is None for one in before.filaments or ())
    )

    if not is_new:
        return None

    return (
        PlateFacts(filaments=before.filaments, settings=before.settings),
        PlateFacts(filaments=after.filaments, settings=after.settings),
    )


def plate_changed(state: PlateState, event: PlateChanged, number: int) -> Applied:
    before = state.now().facts
    filaments = event.filaments if event.filaments is not None else state.filaments_here
    changed = replace(
        state,
        filaments_here=filaments,
        settings_here={**state.settings_here, **event.settings},
        replaced=(),
    )
    changed = _with_copies(changed, event.copies) if event.copies else changed
    after = changed.now().facts

    # What was never known isn't changed but filled in, on both sides (E11).
    if event.filled_in is not None:
        unknown, known = event.filled_in
        changed = in_all_figures(
            changed,
            lambda facts: fill_in(facts, unknown, known),
            only=lambda one: not _names_another_filament(one, known),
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
