"""The events about the project of the plate: a file that joins, an answer, a file that is gone."""

from dataclasses import replace

from filamentry.imports.figures.by_date import Version
from filamentry.imports.figures.compare import compare
from filamentry.imports.figures.events import (
    FileGone,
    FileReadAgain,
    ProjectAnswered,
    ProjectKept,
)
from filamentry.imports.figures.fill_in import linked_to
from filamentry.imports.figures.plate_state import (
    Combination,
    PlateState,
    ProjectHere,
    ProjectQuestion,
    RevisionShapes,
    told,
)
from filamentry.imports.figures.which_project import (
    Decision,
    Gone,
    ProjectFile,
    ProjectReason,
    which_is_project,
)

type Applied = tuple[PlateState, str | None]


def join_project(state: PlateState, question: ProjectQuestion) -> PlateState:
    """The table of "Which file is the project of the plate", for the revisions in the file."""
    new = question.new
    combination = _combination_of(state, new)
    now = state.combination_of_files
    replaces_plate = question.is_same_project_again and _has_revisions_in_use(state, new)

    if combination is None and not replaces_plate:
        # Another shape than its revision has: not the project, and nothing is asked.
        return _with_waiting(state, question)

    asked_at = now if combination is None or replaces_plate else combination
    here = state.project_at(asked_at)
    decision = which_is_project(here.file if here else None, new)

    # A file that lost stays lost. It is still the project where only it can be.
    if here is not None and new.file in state.rejected:
        decision = Decision(False)

    if decision.becomes and decision.reason is not None:
        return _becomes_project(state, question, decision.reason)

    if decision.becomes is False:
        return _with_version(state, new) if new.saved_at is not None else state

    return _asked_within_drop(state, replace(question, combination=asked_at))


def _combination_of(state: PlateState, file: ProjectFile) -> Combination | None:
    """Which revisions it holds. None: a shape in it isn't the one of its revision."""
    objects = file.facts.objects

    # A file that doesn't list what is on this plate is about the plate as it is.
    if objects is None:
        return state.combination(state.contents)

    for one in objects:
        shapes = state.revisions.get(one.revision or "")
        current = shapes.current if shapes else None

        if shapes and current and current.is_another(one, shapes.accepted):
            return None

    return state.combination(objects)


def _has_revisions_in_use(state: PlateState, file: ProjectFile) -> bool:
    in_use = {one.part: one.revision for one in state.contents}
    in_file: dict[str | None, set[str | None]] = {}

    for one in file.facts.objects or ():
        # The file can call it a part that was merged into another one, and then it can hold
        # several revisions of that part.
        part = state.part_of.get(one.revision or "", one.part)
        in_file.setdefault(part, set()).add(one.revision)

    return all(
        part not in in_use or in_use[part] in revisions for part, revisions in in_file.items()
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


def _with_waiting(state: PlateState, question: ProjectQuestion) -> PlateState:
    others = tuple(one for one in state.waiting if one.new.file != question.new.file)

    return replace(state, waiting=(*others, question))


def with_files_that_fit(state: PlateState, revision: str) -> PlateState:
    """``revision`` got another size by its unit (E23), so a 3MF that waited can have its shape now.

    They come in the order in which they were added, and the table decides between them. A file that
    loses here stays lost. The owner changed nothing else: what is set here and what is on the plate
    stay, whatever the file says.
    """
    for question in state.waiting:
        holds_revision = any(one.revision == revision for one in question.new.facts.objects or ())

        if not holds_revision or _combination_of(state, question.new) is None:
            continue

        left = tuple(one for one in state.waiting if one is not question)
        joined = join_project(
            replace(state, waiting=left),
            replace(question, is_whole_project=False, is_same_project_again=False),
        )
        state = replace(joined, told=state.told, parts=state.parts)

    return state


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
        return _with_waiting(state, question)

    before = state.now().facts
    changed = _with_version(state, file)
    others = tuple(one for one in state.projects if one.combination != combination)
    changed = replace(changed, projects=(*others, ProjectHere(combination, file, reason)))
    objects = file.facts.objects

    # A new version of the project says what is on the plate, also when nobody linked it yet.
    if objects and _has_revisions_in_use(state, file):
        is_linked = any(one.revision for one in objects)

        if is_linked or question.is_same_project_again or not state.contents:
            changed = told(changed, objects)

    is_on_plate = combination == changed.combination_of_files

    if question.is_whole_project and is_on_plate:
        # The file counts, and the page names what it replaces (B34.22).
        replaced = () if state.changes.is_empty else compare(file.facts, before).differences
        changed = replace(changed.without_changes(), replaced=replaced)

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


def project_kept(state: PlateState, event: ProjectKept, number: int) -> Applied:
    """``fold`` told the plate before its first event."""
    return state, None


def file_gone(state: PlateState, event: FileGone, number: int) -> Applied:
    if event.revision is not None:
        shapes = state.revisions.get(event.revision)

        if shapes is None:
            return state, None

        without = {event.revision: _without_file(shapes, event.file)}

        return replace(state, revisions={**state.revisions, **without}), None

    projects = tuple(
        replace(here, file=replace(here.file, gone=event.how))
        if here.file.file == event.file
        else here
        for here in state.projects
    )
    questions = tuple(one for one in state.questions if one.new.file != event.file)
    waiting = tuple(one for one in state.waiting if one.new.file != event.file)
    changed = replace(state, projects=projects, questions=questions, waiting=waiting)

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

        facts = linked_to(file.facts.objects or ())(event.facts)

        return replace(file, facts=facts, saved_at=event.saved_at or file.saved_at)

    changed = replace(
        state,
        projects=tuple(replace(here, file=read_again(here.file)) for here in state.projects),
        versions=tuple(
            replace(
                one,
                facts=linked_to(one.facts.objects or ())(event.facts),
                saved_at=event.saved_at or one.saved_at,
            )
            if one.file == event.file
            else one
            for one in state.versions
        ),
        questions=tuple(replace(one, new=read_again(one.new)) for one in state.questions),
        waiting=tuple(replace(one, new=read_again(one.new)) for one in state.waiting),
        sets={
            set_id: replace(
                one,
                figures=replace(
                    one.figures,
                    made_for=linked_to(one.figures.made_for.objects or ())(
                        event.made_for or event.facts
                    ),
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
