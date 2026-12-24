"""The events that bring figures, or say which of them count."""

from dataclasses import replace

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
    Origin,
    PlateFacts,
    ShapeAnswer,
    with_filaments,
)
from filamentry.imports.figures.fill_in import in_all_facts, name_filaments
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
    figures = event.figures
    state = replace(state, part_of={**state.part_of, **event.part_of})
    for_filaments = None if event.is_whole_project else _for_other_filament(state, event)

    if event.project is not None and for_filaments is None:
        question = ProjectQuestion(
            frozenset(), event.project, event.is_whole_project, event.is_same_project_again
        )
        state = join_project(state, question)

    if figures is None:
        return state, None

    if figures.for_filaments is None and for_filaments is not None:
        figures = replace(figures, for_filaments=for_filaments)

    figures = replace(
        figures, number=number, given_to=figures.given_to or _not_in_use(state, figures)
    )
    figures = _joined(state, figures)

    if event.is_confirmed:
        plate = state.now(figures.given_to).facts
        confirmation = Confirmation(number, plate, figures.made_for)
        figures = replace(figures, confirmations=(confirmation,))

    return _added(state, figures)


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

    if there is not None and is_same_set(there.figures, figures):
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


def figures_typed(state: PlateState, event: FiguresTyped, number: int) -> Applied:
    """Made for the plate as it is now, so typed figures that are complete are current."""
    figures = event.figures
    now = state.now(figures.given_to).facts

    if figures.for_filaments is not None:
        now = with_filaments(now, figures.for_filaments)

    figures = replace(
        figures,
        number=number,
        made_for=now,
    )
    figures = _joined(state, figures)
    there = state.in_use(figures.for_filaments)
    state = replace(state, sets={**state.sets, figures.id: SetState(figures, chosen=number)})

    if there is not None and not there.figures.is_complete and not figures.is_complete:
        # What the owner knows so far takes the place of what was known before.
        return _put_in_use(state, figures.id), None

    return state, figures.id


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

    if entry is None:
        return state, None

    figures = entry.figures
    confirmation = Confirmation(number, state.plate_for(entry).facts, figures.made_for)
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

    state = replace(state, sets={**state.sets, event.figures: replace(entry, figures=figures)})
    # A name that nobody knew is filled in on both sides, so the figures stay as current as before.
    state = in_all_facts(state, name_filaments(event.lines))

    return state, event.figures if entry.place is Place.BESIDE else None


# --- "Is this the shape you sliced?" --------------------------------------------------------------


def shape_answered(state: PlateState, event: ShapeAnswered, number: int) -> Applied:
    entry = state.sets.get(event.figures)

    if entry is None:
        return state, None

    now = state.plate_for(entry).facts
    answers = dict.fromkeys(shape_keys(now), event.answer)
    figures = replace(entry.figures, shape_answers={**entry.figures.shape_answers, **answers})

    if event.answer is ShapeAnswer.YES:
        figures = _with_shape(figures, now)
    else:
        figures = replace(figures, refused_number=number)

    return replace(state, sets={**state.sets, event.figures: replace(entry, figures=figures)}), None


def _with_shape(figures: FigureSet, now: PlateFacts) -> FigureSet:
    """The shape is filled in where there was none, so the state stays what it was."""

    def filled(facts: PlateFacts) -> PlateFacts:
        had_shape = any(one.shape or one.unread_in for one in facts.objects or ())

        return facts if had_shape else replace(facts, objects=now.objects)

    confirmations = tuple(replace(one, plate=filled(one.plate)) for one in figures.confirmations)
    made_for = filled(figures.made_for) if figures.holds_shape else figures.made_for

    return replace(figures, made_for=made_for, confirmations=confirmations)
