"""The events that change the plate: its parts, their shapes, its project and its settings."""

from collections.abc import Mapping
from dataclasses import replace

from filamentry.imports.figures.by_date import ChangeHere, ShapeSource, Version
from filamentry.imports.figures.compare import compare
from filamentry.imports.figures.events import (
    ContentsSet,
    FileGone,
    FileReadAgain,
    PlateChanged,
    ProjectAnswered,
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
    Combination,
    PlateState,
    ProjectHere,
    ProjectQuestion,
    RevisionShape,
    RevisionShapes,
    as_contents,
)
from filamentry.imports.figures.which_project import (
    Gone,
    ProjectFile,
    ProjectReason,
    which_is_project,
)

type Applied = tuple[PlateState, str | None]


# --- Shapes of a revision -------------------------------------------------------------------------


def shape_given(state: PlateState, event: ShapeGiven, number: int) -> Applied:
    before = state.revisions.get(event.revision, RevisionShapes(event.part))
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

    projects = dict(after.projects)

    if old in projects:
        projects.setdefault(new, projects.pop(old))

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
    changed = replace(state, contents=as_contents(event.objects))

    if event.is_change:
        return _logged(state, changed, event.at), None

    # The parts were linked, or are known now: that fills in both sides.
    linked = in_all_facts(changed, link_objects(event.objects))

    return _projects_moved_along(state, linked), None


def revision_in_use(state: PlateState, event: RevisionInUse, number: int) -> Applied:
    contents = tuple(
        replace(one, revision=event.revision) if one.part == event.part else one
        for one in state.contents
    )

    if contents == state.contents:
        return state, None

    changed = replace(state, contents=contents)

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
    changed = replace(state, changes=changes, contents=contents)
    after = changed.now().facts

    # What was never known isn't changed but filled in, on both sides (E11).
    changed = in_all_figures(changed, lambda facts: fill_in(facts, before, after))

    if compare(after, before).differences:
        return _logged(state, changed, event.at), None

    return changed, None


# --- The project ----------------------------------------------------------------------------------


def join_project(state: PlateState, question: ProjectQuestion) -> PlateState:
    """The table of "Which file is the project of the plate", for the revisions in the file."""
    new = question.new
    combination = _combination_of(state, new)
    now = state.combination(state.contents)
    replaces_plate = question.is_same_project_again and _has_revisions_in_use(state, new)

    if combination is None and not replaces_plate:
        # Another shape than its revision has: never the project, and nothing is asked.
        return state

    asked_at = now if combination is None or replaces_plate else combination
    here = state.projects.get(asked_at)
    decision = which_is_project(here.file if here else None, new)

    if decision.becomes and decision.reason is not None:
        return _becomes_project(state, question, decision.reason)

    if decision.becomes is False:
        return _with_version(state, new) if new.saved_at is not None else state

    return _asked_within_drop(state, replace(question, combination=asked_at))


def _combination_of(state: PlateState, file: ProjectFile) -> Combination | None:
    """Which revisions it holds. None: a shape in it isn't the one of its revision."""
    objects = file.facts.objects or ()

    for one in objects:
        shapes = state.revisions.get(one.revision or "")
        current = shapes.current if shapes else None

        if shapes and current and current.is_another(one, shapes.accepted):
            return None

    return state.combination(objects)


def _has_revisions_in_use(state: PlateState, file: ProjectFile) -> bool:
    in_use = {one.part: one.revision for one in state.contents}

    return all(
        one.part not in in_use or in_use[one.part] == one.revision
        for one in file.facts.objects or ()
    )


def _asked_within_drop(state: PlateState, question: ProjectQuestion) -> PlateState:
    """Files of one drop are decided among themselves first; the ones that are left are asked."""
    for other in state.questions:
        if other.combination != question.combination or other.new.drop != question.new.drop:
            continue

        if question.new.drop is None:
            continue

        among = which_is_project(other.new, question.new)

        if among.becomes is False:
            return state

        if among.becomes:
            left = tuple(one for one in state.questions if one is not other)

            return replace(state, questions=(*left, question))

    return replace(state, questions=(*state.questions, question))


def _with_version(state: PlateState, file: ProjectFile) -> PlateState:
    version = Version(file.file, file.facts, file.saved_at)

    return replace(state, versions=(*state.versions, version))


def _becomes_project(
    state: PlateState, question: ProjectQuestion, reason: ProjectReason
) -> PlateState:
    file = question.new
    combination = _combination_of(state, file)

    if combination is None:
        # It has another shape, so it can only be the project of a revision that is still to come.
        return state

    before = state.now().facts
    changed = _with_version(state, file)
    changed = replace(changed, projects={**state.projects, combination: ProjectHere(file, reason)})
    contents = as_contents(file.facts.objects or ())

    if contents and _has_revisions_in_use(state, file):
        changed = replace(changed, contents=contents)

    is_on_plate = combination == changed.combination(changed.contents)

    if question.is_whole_project and is_on_plate:
        # The file counts, and the page names what it replaces (B34.22).
        replaced = () if state.changes.is_empty else compare(file.facts, before).differences
        changed = replace(changed, changes=Changes(), replaced=replaced)

    return _asked_again(changed, combination)


def _asked_again(state: PlateState, combination: Combination) -> PlateState:
    """The other open questions meet the project that counts now, the oldest first."""
    waiting = [one for one in state.questions if one.combination == combination]
    state = replace(
        state, questions=tuple(one for one in state.questions if one.combination != combination)
    )

    for question in waiting:
        state = join_project(state, question)

    return state


def project_answered(state: PlateState, event: ProjectAnswered, number: int) -> Applied:
    asked = next((one for one in state.questions if one.new.file == event.file), None)

    if asked is None:
        return state, None

    left = replace(state, questions=tuple(one for one in state.questions if one is not asked))

    if event.is_new_file:
        return _becomes_project(left, asked, ProjectReason.ANSWER), None

    if asked.new.saved_at is not None:
        left = _with_version(left, asked.new)

    return left, None


def file_gone(state: PlateState, event: FileGone, number: int) -> Applied:
    projects = {
        combination: replace(here, file=replace(here.file, gone=event.how))
        if here.file.file == event.file
        else here
        for combination, here in state.projects.items()
    }
    questions = tuple(one for one in state.questions if one.new.file != event.file)
    changed = replace(state, projects=projects, questions=questions)

    if event.how is Gone.MOVED:
        # Its figures go along; the plate it leaves loses them.
        sets = {
            set_id: one for set_id, one in changed.sets.items() if one.figures.file != event.file
        }
        changed = replace(changed, sets=sets)

    revisions = {
        revision: _without_file(shapes, event.file)
        for revision, shapes in changed.revisions.items()
    }

    return replace(changed, revisions=revisions), None


def _without_file(shapes: RevisionShapes, file: str) -> RevisionShapes:
    """The revision gets back the shape it had before, once no file has the present one."""
    current = shapes.current
    known = tuple(replace(one, files=one.files - {file}) for one in shapes.known)

    if current is None or file not in current.files or known[-1].files:
        return replace(shapes, known=known)

    if len(known) > 1:
        return replace(shapes, known=known[:-1])

    return replace(shapes, known=known, is_file_gone=True)


def file_read_again(state: PlateState, event: FileReadAgain, number: int) -> Applied:
    def read_again(file: ProjectFile) -> ProjectFile:
        if file.file != event.file:
            return file

        facts = link_objects(file.facts.objects or ())(event.facts)

        return replace(file, facts=facts, saved_at=event.saved_at or file.saved_at)

    changed = replace(
        state,
        projects={
            combination: replace(here, file=read_again(here.file))
            for combination, here in state.projects.items()
        },
        versions=tuple(
            replace(
                one,
                facts=link_objects(one.facts.objects or ())(event.facts),
                saved_at=event.saved_at or one.saved_at,
            )
            if one.file == event.file
            else one
            for one in state.versions
        ),
        questions=tuple(replace(one, new=read_again(one.new)) for one in state.questions),
        sets={
            set_id: replace(
                one,
                figures=replace(
                    one.figures,
                    made_for=link_objects(one.figures.made_for.objects or ())(event.facts),
                    sliced_at=event.sliced_at or one.figures.sliced_at,
                ),
            )
            if one.figures.file == event.file
            else one
            for set_id, one in state.sets.items()
        },
    )

    # A date that was found can decide an open question. An answer that was given stays.
    for combination in {one.combination for one in changed.questions}:
        changed = _asked_again(changed, combination)

    return changed, None
