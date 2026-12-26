"""Filling in what was never known, on both sides, so that it doesn't count as a change."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

from filamentry.imports.figures.facts import (
    FigureSet,
    Line,
    Origin,
    Placement,
    PlateFacts,
    PlateFilament,
    PlateObject,
    copies_of,
)
from filamentry.imports.figures.plate_state import PlateState

type Change = Callable[[PlateFacts], PlateFacts]


def in_all_figures(
    state: PlateState, change: Change, *, only: Callable[[FigureSet], bool] | None = None
) -> PlateState:
    """``change`` in what every set was made for, and in the plate of every confirmation."""
    sets = {
        set_id: replace(entry, figures=in_figures(entry.figures, change))
        if only is None or only(entry.figures)
        else entry
        for set_id, entry in state.sets.items()
    }

    return replace(state, sets=sets)


def in_figures(figures: FigureSet, change: Change) -> FigureSet:
    """``change`` in what one set was made for, and in the plate of its confirmations."""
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


def with_shape_of(now: PlateFacts, contents: Sequence[PlateObject]) -> Change:
    """The shape of the plate now, for objects that had none.

    Only the shape and how it lies: another number of copies or another revision stays a
    difference, and paint that nobody knew stays unknown. ``contents`` are the parts on the plate
    now, with their copies.
    """

    def with_shape(facts: PlateFacts) -> PlateFacts:
        if not facts.objects:
            objects = [_only_shape(one) for one in now.objects or ()]
        else:
            objects = [
                found
                for one in facts.objects
                for found in _shape_filled_in(one, now.objects or (), contents)
            ]

        return replace(facts, objects=tuple(objects) or None)

    return with_shape


def _only_shape(one: PlateObject) -> PlateObject:
    return PlateObject(
        one.placements,
        one.shape,
        one.unread_in,
        part=one.part,
        revision=one.revision,
        name=one.name,
    )


def _shape_filled_in(
    known: PlateObject, now: Sequence[PlateObject], contents: Sequence[PlateObject]
) -> list[PlateObject]:
    """One entry for each shape that its revision has."""
    if known.shape or known.unread_in or known.part is None:
        return [known]

    of_revision = [one for one in now if _is_same_revision(one, known)]
    copies_now = sum(one.copies for one in contents if _is_same_revision(one, known))

    # Together they are as many as before, so they lie as they do now.
    if known.copies != copies_now:
        of_revision = _with_as_many_copies(of_revision, known.copies, copies_now)

    return [
        replace(known, shape=one.shape, unread_in=one.unread_in, placements=one.placements)
        for one in of_revision
    ] or [known]


def _is_same_revision(one: PlateObject, other: PlateObject) -> bool:
    return (one.part, one.revision) == (other.part, other.revision)


def _with_as_many_copies(
    shapes: Sequence[PlateObject], copies_then: int, copies_now: int
) -> list[PlateObject]:
    """The shapes in the number of then.

    A file counts the objects of a part together in the contents of the plate, and the shapes of an
    STL each have that number. So each shape keeps its share of it. Empty when that gives no whole
    number: nobody knows how many there were of each.
    """
    placements: dict[tuple[str | None, str | None], tuple[Placement, ...]] = {}

    for one in shapes:
        key = (one.shape, one.unread_in)
        placements[key] = placements.get(key, ()) + one.placements

    found = []

    for (shape, unread_in), of_shape in placements.items():
        copies = sum(one.copies for one in of_shape) * copies_then

        if not copies_now or copies % copies_now:
            return []

        found.append(PlateObject(copies_of(of_shape, copies // copies_now), shape, unread_in))

    return found


def contents_filled_in(state: PlateState, now: PlateFacts, *, with_shapes: bool) -> PlateState:
    """What is on the plate, for figures from before anybody said it (E11).

    ``with_shapes`` False: the shape came with the contents, so the owner is asked about it (E12).
    What a file says about its own plate stays what it says.
    """
    objects = now.objects

    if objects and not with_shapes:
        objects = tuple(
            replace(one, shape=None, unread_in=None, placements=_bare(one)) for one in objects
        )

    def filled(facts: PlateFacts) -> PlateFacts:
        return facts if facts.objects else replace(facts, objects=objects)

    def with_contents(figures: FigureSet) -> FigureSet:
        confirmations = tuple(
            replace(one, plate=filled(one.plate)) for one in figures.confirmations
        )
        is_about_plate = figures.origin in (Origin.TYPED, Origin.LAST_PRINT)
        made_for = (
            filled(figures.made_for)
            if is_about_plate and figures.is_plate_known
            else figures.made_for
        )

        return replace(figures, made_for=made_for, confirmations=confirmations)

    sets = {
        set_id: replace(entry, figures=with_contents(entry.figures))
        for set_id, entry in state.sets.items()
    }

    return replace(state, sets=sets)


def _bare(one: PlateObject) -> tuple[Placement, ...]:
    return (Placement(one.copies),)


def named_lines(before: Sequence[Line], after: Sequence[Line]) -> list[Line]:
    """The lines that got a material or colour which they didn't have."""
    known = {line.channel: line for line in before}

    return [
        line
        for line in after
        if (old := known.get(line.channel)) is not None
        and (old.material or line.material, old.colour or line.colour) != (old.material, old.colour)
    ]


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
            and _is_same_material(one.material, line.material)
            else one
            for one in facts.filaments
        )

        return replace(facts, filaments=filaments)

    return with_names


def _is_same_material(one: str | None, other: str | None) -> bool:
    """Or not known to be another one: slots can be numbered differently in two files."""
    return one is None or other is None or one.casefold() == other.casefold()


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
