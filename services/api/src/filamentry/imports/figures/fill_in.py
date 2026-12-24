"""Filling in what was never known, on both sides, so that it doesn't count as a change."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

from filamentry.imports.figures.facts import (
    FigureSet,
    Line,
    PlateFacts,
    PlateFilament,
    PlateObject,
)
from filamentry.imports.figures.plate_state import PlateState

type Change = Callable[[PlateFacts], PlateFacts]


def in_all_figures(
    state: PlateState, change: Change, *, only: Callable[[FigureSet], bool] | None = None
) -> PlateState:
    """``change`` in what every set was made for, and in the plate of every confirmation."""
    sets = {
        set_id: replace(entry, figures=_figures_with(entry.figures, change))
        if only is None or only(entry.figures)
        else entry
        for set_id, entry in state.sets.items()
    }

    return replace(state, sets=sets)


def _figures_with(figures: FigureSet, change: Change) -> FigureSet:
    confirmations = tuple(replace(one, plate=change(one.plate)) for one in figures.confirmations)

    # What a file without a shape says stays what it says.
    made_for = change(figures.made_for) if figures.holds_shape else figures.made_for

    return replace(figures, made_for=made_for, confirmations=confirmations)


def in_all_facts(state: PlateState, change: Change) -> PlateState:
    """As ``in_all_figures``, and also in the projects, versions and earlier changes."""
    state = in_all_figures(state, change)
    sets = {
        set_id: replace(
            entry,
            figures=replace(entry.figures, made_for=change(entry.figures.made_for)),
        )
        for set_id, entry in state.sets.items()
    }

    return replace(
        state,
        sets=sets,
        projects=tuple(
            replace(here, file=replace(here.file, facts=change(here.file.facts)))
            for here in state.projects
        ),
        questions=tuple(
            replace(one, new=replace(one.new, facts=change(one.new.facts)))
            for one in state.questions
        ),
        versions=tuple(replace(one, facts=change(one.facts)) for one in state.versions),
        change_log=tuple(
            replace(one, before=change(one.before), after=change(one.after))
            for one in state.change_log
        ),
    )


def link_objects(contents: Sequence[PlateObject]) -> Change:
    """Gives the objects of a file the part and revision that they turned out to be."""
    by_name = {one.name: one for one in contents if one.name}

    def linked(facts: PlateFacts) -> PlateFacts:
        if facts.objects is None:
            return facts

        objects = tuple(
            replace(one, part=known.part, revision=known.revision)
            # Never another revision of the same part: that is a change, and not a link.
            if (known := by_name.get(one.name or "")) is not None and known.part != one.part
            else one
            for one in facts.objects
        )

        return replace(facts, objects=objects)

    return linked


def name_filaments(lines: Sequence[Line]) -> Change:
    """The material and colour of filaments that a file or the plate left unnamed."""
    named = {line.channel: line for line in lines}

    def with_names(facts: PlateFacts) -> PlateFacts:
        if facts.filaments is None:
            return facts

        filaments = tuple(
            replace(
                one,
                material=one.material or line.material,
                colour=one.colour or line.colour,
            )
            if (line := named.get(one.channel or 0)) is not None
            else one
            for one in facts.filaments
        )

        return replace(facts, filaments=filaments)

    return with_names


def fill_in(facts: PlateFacts, before: PlateFacts, after: PlateFacts) -> PlateFacts:
    """What the plate didn't know ``before`` and does ``after``, where ``facts`` lack it too."""
    new_settings: Mapping[str, str] = {
        key: value
        for key, value in after.settings.items()
        if key not in before.settings and key not in facts.settings
    }
    filled = facts

    if new_settings:
        filled = replace(filled, settings={**filled.settings, **new_settings})

    if not before.filaments and not facts.filaments and after.filaments:
        filled = replace(filled, filaments=after.filaments)
    elif before.filaments and facts.filaments and after.filaments:
        filaments = _filaments_filled_in(facts.filaments, before.filaments, after.filaments)
        filled = replace(filled, filaments=filaments)

    return filled


def _filaments_filled_in(
    known: tuple[PlateFilament, ...],
    before: tuple[PlateFilament, ...],
    after: tuple[PlateFilament, ...],
) -> tuple[PlateFilament, ...]:
    """The material or colour of a filament that had none."""
    named = {one.channel: one for one in after}
    unnamed = {one.channel for one in before if one.material is None or one.colour is None}

    return tuple(
        replace(
            one,
            material=one.material or named[one.channel].material,
            colour=one.colour or named[one.channel].colour,
        )
        if one.channel in unnamed and one.channel in named
        else one
        for one in known
    )
