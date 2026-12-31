"""The events that bring figures, or say which of them count."""

from dataclasses import replace

from filamentry.imports.contracts import MIN_PRINT_ESTIMATE_S
from filamentry.imports.figures.events import (
    FiguresChosen,
    FiguresCompleted,
    FiguresConfirmed,
    FiguresTyped,
    FileJoined,
    LastPrintRecorded,
    ShapeAnswered,
)
from filamentry.imports.figures.facts import (
    Confirmation,
    FigureSet,
    Filament,
    Line,
    Origin,
    PlateFacts,
    ShapeAnswer,
    with_filaments,
)
from filamentry.imports.figures.fill_in import (
    Change,
    in_figures,
    name_filaments,
    named_lines,
    with_shape_of,
)
from filamentry.imports.figures.fold_project import Applied, join_project
from filamentry.imports.figures.place import ChoiceReason, Place, is_same_set, must_ask
from filamentry.imports.figures.plate_state import (
    OpenChoice,
    PlateState,
    ProjectQuestion,
    SetState,
)
from filamentry.imports.figures.state import State, shape_keys
from filamentry.imports.figures.which_project import other_filaments


def file_joined(state: PlateState, event: FileJoined, number: int) -> Applied:
    state, figures = _with_project(state, event, number)

    if figures is None:
        return state, None

    figures = _joined(state, figures)

    if event.is_confirmed and event.plate is not None:
        confirmation = Confirmation(number, event.plate, figures.made_for)
        figures = replace(figures, confirmations=(confirmation,))

    return _added(state, figures)


def plate_when_joining(state: PlateState, event: FileJoined) -> PlateFacts | None:
    """The plate that a tick while adding the file is about: its own project counts already."""
    state, figures = _with_project(state, event, 0)

    return state.now(figures.given_to).facts if figures else None


def _with_project(
    state: PlateState, event: FileJoined, number: int
) -> tuple[PlateState, FigureSet | None]:
    figures = event.figures
    state = replace(state, parts=state.parts.with_revisions(event.part_of))
    for_filaments = None if event.is_whole_project else _for_other_filament(state, event)

    if event.project is not None and for_filaments is None:
        question = ProjectQuestion(
            frozenset(),
            event.project,
            event.is_whole_project or event.has_one_part,
            event.is_same_project_again,
        )
        state = join_project(state, question)

    if figures is None:
        return state, None

    if figures.for_filaments is None and for_filaments is not None:
        figures = replace(figures, for_filaments=for_filaments)

    figures = replace(
        figures, number=number, given_to=figures.given_to or _not_in_use(state, figures)
    )

    return state, figures


def _for_other_filament(state: PlateState, event: FileJoined) -> tuple[Filament, ...] | None:
    """A 3MF with figures for another filament than the project here has is kept for that one."""
    if event.project is None or event.figures is None:
        return None

    here = state.project

    return other_filaments(here.file.facts, event.project.facts) if here else None


def _not_in_use(state: PlateState, figures: FigureSet) -> frozenset[str]:
    """Figures for a revision that isn't in use wait for it, also when only the file says so."""
    in_use = {one.part: one.revision for one in state.contents}

    return frozenset(
        revision
        for part, revision in figures.made_for.revisions
        if part in in_use and in_use[part] != revision
    )


def _joined(state: PlateState, figures: FigureSet) -> FigureSet:
    """What the plate was when these figures came: its revisions, and whether it had a shape."""
    objects = state.now(figures.given_to).facts.objects or ()

    return replace(
        figures,
        joined_with=_revisions_joined(state, figures),
        joined_without_shape=not any(one.shape or one.unread_in for one in objects),
    )


def _revisions_joined(state: PlateState, figures: FigureSet) -> frozenset[tuple[str, str]]:
    contents = state.contents_with(figures.given_to)

    return frozenset((one.part, one.revision) for one in contents if one.part and one.revision)


def _added(state: PlateState, figures: FigureSet) -> Applied:
    """New figures take over when they are current, unless the owner is asked which count."""
    there = state.in_use(figures.for_filaments)

    if there is not None and _joins_first_set(state, there, figures):
        same = replace(there, more_files=(*there.more_files, figures.file or figures.id))
        sets = {**state.sets, there.figures.id: same}

        return replace(state, sets=sets), None

    entry = SetState(figures, chosen=figures.number if figures.confirmations else 0)
    state = replace(state, sets={**state.sets, figures.id: entry})

    if there is None or state.verdict(there.figures.id).state is not State.CURRENT:
        return state, figures.id

    if state.verdict(figures.id).state is not State.CURRENT:
        return state, figures.id

    reason = must_ask(
        there.figures, figures, has_project=state.project_of(state.contents) is not None
    )

    if reason is None:
        return state, figures.id

    choice = OpenChoice(there.figures.id, figures.id, reason)
    state = replace(state, choices=(*state.choices, choice))

    # Against the owner's own figures the new ones are chosen; otherwise the ones there stay.
    if reason is ChoiceReason.TYPED_THERE:
        return state, figures.id

    unchosen = replace(state.sets[figures.id], chosen=0)

    return replace(state, sets={**state.sets, figures.id: unchosen}), None


def _joins_first_set(state: PlateState, there: SetState, figures: FigureSet) -> bool:
    """The same figures are no second set, unless their file brings what the first one misses."""
    if not is_same_set(there.figures, figures):
        return False

    if state.verdict(there.figures.id).state is State.CURRENT:
        return True

    # A tick or another slicing date can make these count where the first ones don't.
    return not figures.confirmations and figures.sliced_at == there.figures.sliced_at


def figures_typed(state: PlateState, event: FiguresTyped, number: int) -> Applied:
    """Made for the plate as it was at that moment, so complete ones are current at first."""
    figures = event.figures
    now = event.plate or PlateFacts()

    if figures.for_filaments is not None:
        now = with_filaments(now, figures.for_filaments)

    figures = replace(
        figures,
        number=number,
        made_for=_with_used(now, figures.lines),
        is_plate_known=event.plate is not None,
    )
    figures = _joined(state, figures)
    there = state.in_use(figures.for_filaments)
    state = replace(state, sets={**state.sets, figures.id: SetState(figures, chosen=number)})

    if there is not None and not there.figures.is_complete and not figures.is_complete:
        # What the owner knows so far takes the place of what was known before.
        return _put_in_use(state, figures.id), None

    return state, figures.id


def _with_used(plate: PlateFacts, lines: tuple[Line, ...]) -> PlateFacts:
    """A filament that the owner gives grams for is surely used, also when the project can't say."""
    given = {line.channel for line in lines if not line.not_used and line.grams != 0}

    if plate.filaments is None:
        return plate

    filaments = tuple(
        replace(one, is_used=one.is_used or one.channel in given) for one in plate.filaments
    )

    return replace(plate, filaments=filaments)


def _put_in_use(state: PlateState, set_id: str) -> PlateState:
    key = state.filament_key(state.sets[set_id].figures)
    sets = {
        other_id: replace(entry, place=Place.HISTORY)
        if entry.place is Place.IN_USE and state.filament_key(entry.figures) == key
        else entry
        for other_id, entry in state.sets.items()
    }
    sets[set_id] = replace(sets[set_id], place=Place.IN_USE)

    return replace(state, sets=sets)


def last_print_recorded(state: PlateState, event: LastPrintRecorded, number: int) -> Applied:
    """Only the last good print counts, and only while nothing else is current."""
    duration = event.figures.duration_s

    if duration is not None and duration < MIN_PRINT_ESTIMATE_S:
        return state, None

    before = [
        set_id
        for set_id, entry in state.sets.items()
        if entry.figures.origin is Origin.LAST_PRINT
        and entry.figures.for_filaments == event.figures.for_filaments
    ]
    was_in_use = any(state.sets[set_id].place is Place.IN_USE for set_id in before)
    sets = {set_id: entry for set_id, entry in state.sets.items() if set_id not in before}
    figures = replace(event.figures, number=number)
    sets[figures.id] = SetState(figures, Place.IN_USE if was_in_use else Place.BESIDE)

    return replace(state, sets=sets), None


def figures_confirmed(state: PlateState, event: FiguresConfirmed, number: int) -> Applied:
    entry = state.sets.get(event.figures)

    # Without the plate of that moment nobody knows what was confirmed.
    if entry is None or event.plate is None:
        return state, None

    figures = entry.figures
    confirmation = Confirmation(number, event.plate, figures.made_for)
    figures = replace(figures, confirmations=(*figures.confirmations, confirmation))
    confirmed = replace(entry, figures=figures, chosen=number)

    return replace(state, sets={**state.sets, event.figures: confirmed}), event.figures


def figures_chosen(state: PlateState, event: FiguresChosen, number: int) -> Applied:
    entry = state.sets.get(event.figures)

    if entry is None:
        return state, None

    choices = tuple(one for one in state.choices if event.figures not in (one.there, one.new))
    sets = {**state.sets, event.figures: replace(entry, chosen=number)}

    return replace(state, sets=sets, choices=choices), event.figures


def figures_completed(state: PlateState, event: FiguresCompleted, number: int) -> Applied:
    entry = state.sets.get(event.figures)

    if entry is None:
        return state, None

    figures = replace(
        entry.figures,
        lines=event.lines,
        total_grams=event.total_grams,
        duration_s=event.duration_s,
        has_conflict=event.has_conflict,
        has_time_conflict=event.has_time_conflict,
    )

    named = named_lines(entry.figures.lines, event.lines)

    if named:
        name = name_filaments(named)
        # Also in what a file without a shape says: the owner completes that file here.
        figures = replace(in_figures(figures, name), made_for=name(figures.made_for))
        state = _named_on_plate(state, entry, name)

    state = replace(state, sets={**state.sets, event.figures: replace(entry, figures=figures)})

    return state, event.figures if entry.place is Place.BESIDE else None


def _named_on_plate(state: PlateState, entry: SetState, name: Change) -> PlateState:
    """A name that the plate didn't know either is filled in there too, so that the figures stay as
    current as before. Nothing was said about other sets, projects and versions."""
    if entry.figures.for_filaments is not None:
        return state

    view = state.view_for(entry)
    of_view = view.project_of(view.contents_with(state.compared_with(entry)))
    here = of_view

    if view is not state and of_view is not None:
        file = of_view.file.file
        here = next((one for one in state.projects if one.file.file == file), None)

    projects = tuple(
        replace(one, file=replace(one.file, facts=name(one.file.facts))) if one is here else one
        for one in state.projects
    )

    return replace(state, projects=projects)


# --- "Is this the shape you sliced?" --------------------------------------------------------------


def shape_answered(state: PlateState, event: ShapeAnswered, number: int) -> Applied:
    entry = state.sets.get(event.figures)

    if entry is None:
        return state, None

    if event.plate is None and event.answer is ShapeAnswer.YES:
        return state, None

    now = event.plate or state.plate_for(entry).facts
    answers = dict.fromkeys(shape_keys(now), event.answer)
    figures = replace(entry.figures, shape_answers={**entry.figures.shape_answers, **answers})

    if event.answer is ShapeAnswer.YES:
        # Only the shape is filled in, so the state stays what it was.
        figures = in_figures(figures, with_shape_of(now, event.objects))
    else:
        figures = replace(figures, refused_number=number)

    return replace(state, sets={**state.sets, event.figures: replace(entry, figures=figures)}), None
