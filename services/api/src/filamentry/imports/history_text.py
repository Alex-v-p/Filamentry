"""Every sentence that the imports module writes into the history, in one place.

Each one reads like its row in docs/design/D9.md, "What is written down". A kind without a row there
is marked "No row in D9" and uses the closest approved words. The words are stored for good, so a
change here only changes new entries. What stands between the braces is data; see
``activity/sentences.py``.

A model has a history of its own, where the sentence starts with who and the model is "it" or left
out ("You added Plate 2"). ``Words.items`` holds the models with those words.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from filamentry.activity.contracts import Actor, ActorType, LinkedItem, NamePart, Wording
from filamentry.activity.sentences import counted, old_to_new
from filamentry.core.signals import Provenance
from filamentry.imports.figures.facts import Moment, ShapeAnswer
from filamentry.imports.history_format import NOT_SET, sentence_case

_WHO = {
    ActorType.OWNER: "You",
    ActorType.AI: "AI",
    ActorType.APP: "Filamentry",
    ActorType.CONNECTOR: "The printer",
}


@dataclass(frozen=True)
class Words:
    """The sentence of an entry, the line under it and the models with their own sentence."""

    sentence: Wording
    detail: Wording | None = None
    items: tuple[LinkedItem, ...] = ()


@dataclass(frozen=True)
class PlateChange:
    """One plate with an old and a new value, in words."""

    plate: LinkedItem
    old: Wording
    new: Wording


@dataclass(frozen=True)
class SettingChange:
    """The colour, material, printer or nozzle of a plate, in words. None: nobody knew it."""

    field: str
    old: str | None
    new: str | None


@dataclass(frozen=True)
class PlateFigures:
    """The estimate of a plate that a file was attached to. None: it has none."""

    plate: LinkedItem
    old: str | None
    new: str | None


def _own(model: LinkedItem, sentence: Wording, detail: Wording | None) -> LinkedItem:
    return replace(model, sentence=sentence, detail=detail)


def _who(actor: Actor) -> str:
    return _WHO[actor.type]


def _old_to_new(change: PlateChange) -> Wording:
    """``Not set to 2 × Rail.`` Figures that read the same on both sides are written once."""
    if isinstance(change.new, str) and change.old == change.new:
        return f"{sentence_case(change.new)}."

    old = sentence_case(change.old) if isinstance(change.old, str) else change.old

    return t"{old_to_new(old, change.new)}."


def _of_plate(change: PlateChange) -> Wording:
    """``Plate 1: not set to 2 × Rail.``"""
    if isinstance(change.new, str) and change.old == change.new:
        return t"{change.plate}: {change.new}."

    return t"{change.plate}: {old_to_new(change.old, change.new)}."


def _per_plate(changes: Sequence[PlateChange], plates: Sequence[LinkedItem]) -> Wording | None:
    """One line per change. It starts with its plate when the entry is about several of them."""
    if not changes:
        return None

    is_one_plate = len({plate.id for plate in plates}) == 1

    return _one_after_the_other(
        [_old_to_new(change) if is_one_plate else _of_plate(change) for change in changes]
    )


def _figures_line(one: PlateFigures, *, names_plate: bool) -> Wording:
    """``15.00 g to 20.00 g.``, ``The estimate stays: 20.00 g.`` or ``No estimate yet.``"""
    if one.old == one.new:
        line = "no estimate yet." if one.new is None else f"the estimate stays: {one.new}."
    else:
        line = f"{one.old or 'unknown'} to {one.new or 'unknown'}."

    return t"{one.plate}: {line}" if names_plate else sentence_case(line)


def _one_after_the_other(lines: Sequence[Wording]) -> Wording:
    first, *others = lines
    text = first

    for line in others:
        text = t"{text} {line}"

    return text


# --- Reading files ------------------------------------------------------------------------------


def file_read(actor: Actor, model: LinkedItem | None, file_name: str, found: str) -> Words:
    file = NamePart(file_name)
    own = () if model is None else (_own(model, t"{_who(actor)} read {file}", found),)

    return Words(sentence=t"Read {file}", detail=found, items=own)


def file_not_read(actor: Actor, model: LinkedItem | None, file_name: str, reason: str) -> Words:
    file = NamePart(file_name)
    own = () if model is None else (_own(model, t"{_who(actor)} couldn't read {file}", reason),)

    return Words(sentence=t"Couldn't read {file}", detail=reason, items=own)


def file_read_again(actor: Actor, model: LinkedItem | None, file_name: str, result: str) -> Words:
    """``result`` is what was found, or the reason why it failed again."""
    file = NamePart(file_name)
    own = () if model is None else (_own(model, t"{_who(actor)} read {file} again", result),)

    return Words(sentence=t"Read {file} again", detail=result, items=own)


def file_left_out(file_name: str) -> Words:
    return Words(sentence=t"Left out {NamePart(file_name)}", detail="Nothing was added.")


def file_taken_back(model: LinkedItem, file_name: str) -> Words:
    """The undo of adding a file to a model that was there."""
    file = NamePart(file_name)

    return Words(
        sentence=t"Took {file} back out of {model}",
        detail="The model is as it was before. The file waits in All imports.",
        items=(model,),
    )


_SAME_FILE = "They have the same file."


def models_kept_apart(actor: Actor, known: LinkedItem, added: LinkedItem) -> Words:
    who = _who(actor)

    return Words(
        sentence=t"Kept {known} and {added} apart",
        detail=_SAME_FILE,
        items=(
            _own(known, t"{who} kept it and {added} apart", _SAME_FILE),
            _own(added, t"{who} kept it and {known} apart", _SAME_FILE),
        ),
    )


def same_file_linked(actor: Actor, file_name: str, known: LinkedItem, other: LinkedItem) -> Words:
    who = _who(actor)
    file = NamePart(file_name)

    return Words(
        sentence=t"Linked {file} to {known} and {other}",
        detail=_SAME_FILE,
        items=(
            _own(known, t"{who} linked {file} to it and {other}", _SAME_FILE),
            _own(other, t"{who} linked {file} to it and {known}", _SAME_FILE),
        ),
    )


# --- Plates -------------------------------------------------------------------------------------


def plate_added(
    actor: Actor, model: LinkedItem, plate: LinkedItem, contents: Wording, estimate: str | None
) -> Words:
    prints = sentence_case(contents) if isinstance(contents, str) else contents
    detail: Wording = "Contents not set." if contents == NOT_SET else t"{prints}."

    if estimate is not None:
        detail = t"{detail} {sentence_case(estimate)}."

    return Words(
        sentence=t"Added {plate} to {model}",
        detail=detail,
        items=(_own(model, t"{_who(actor)} added {plate}", detail),),
    )


def plate_contents_changed(
    actor: Actor, model: LinkedItem, changes: Sequence[PlateChange]
) -> Words:
    plates = [change.plate for change in changes]
    detail = _per_plate(changes, plates)

    return Words(
        sentence=t"Changed what is on {plates} of {model}",
        detail=detail,
        items=(_own(model, t"{_who(actor)} changed what is on {plates}", detail),),
    )


_OLD_NOW = "The estimate is old now."


def plate_settings_changed(
    actor: Actor,
    model: LinkedItem,
    plate: LinkedItem,
    settings: Sequence[SettingChange],
    *,
    is_old_now: bool,
) -> Words:
    is_one = len(settings) == 1
    what = f"the {settings[0].field}" if is_one else counted(len(settings), "detail")

    lines: list[Wording] = [
        t"{old_to_new(one.old and sentence_case(one.old), one.new)}." for one in settings
    ]
    detail = _one_after_the_other([*lines, *([_OLD_NOW] if is_old_now else [])])

    return Words(
        sentence=t"Changed {what} of {plate} of {model}",
        detail=detail,
        items=(_own(model, t"{_who(actor)} changed {what} of {plate}", detail),),
    )


def shapes_linked(
    actor: Actor, model: LinkedItem, files: Sequence[LinkedItem], parts: Sequence[LinkedItem]
) -> Words:
    """No plate changes: with one, ``plate_contents_changed`` says it."""
    names = [NamePart(file.name or "") for file in files]
    number = counted(len(parts), "part")
    detail = t"{list(parts)}"

    return Words(
        sentence=t"Linked shapes of {names} to {number} of {model}",
        detail=detail,
        items=(_own(model, t"{_who(actor)} linked shapes of {names} to {number}", detail),),
    )


# --- Estimates ----------------------------------------------------------------------------------


def estimate_entered(actor: Actor, model: LinkedItem, change: PlateChange) -> Words:
    detail: Wording = (
        t"Previous estimate unknown. Now {change.new}."
        if change.old == "unknown"
        else _old_to_new(change)
    )

    return Words(
        sentence=t"Entered an estimate for {change.plate} of {model}",
        detail=detail,
        items=(_own(model, t"{_who(actor)} entered an estimate for {change.plate}", detail),),
    )


def filament_named(
    actor: Actor,
    model: LinkedItem,
    plate: LinkedItem,
    materials: Sequence[tuple[str | None, str | None]],
    colours: Sequence[tuple[str | None, str | None]],
) -> Words:
    """The owner named a material or colour that the file doesn't.

    The same name before and after: only the shade of that colour changed.
    """
    what = " and ".join(
        name for name, changes in (("material", materials), ("colour", colours)) if changes
    )
    # Colours are written without a capital, materials as they are named.
    named_colours = [(old.lower() if old else old, new and new.lower()) for old, new in colours]
    changes = [
        f"{new}, another shade" if old == new else f"{old or 'unknown'} to {new}"
        for old, new in [*materials, *named_colours]
    ]
    detail = f"{sentence_case(', '.join(changes))}."

    return Words(
        sentence=t"Entered the {what} of {plate} of {model}",
        detail=detail,
        items=(_own(model, t"{_who(actor)} entered the {what} of {plate}", detail),),
    )


def estimate_confirmed(
    actor: Actor, model: LinkedItem, plate: LinkedItem, detail: Wording
) -> Words:
    return Words(
        sentence=t"Confirmed the estimate of {plate} of {model}",
        detail=detail,
        items=(_own(model, t"{_who(actor)} confirmed the estimate of {plate}", detail),),
    )


# More names than this make the line too long.
_PLATES_NAMED = 5


def estimates_confirmed(actor: Actor, model: LinkedItem, plates: Sequence[LinkedItem]) -> Words:
    """``Plate 1, Plate 2, Plate 3, Plate 4, Plate 5 and 7 more.``"""
    number = counted(len(plates), "plate")
    named: list[Wording | LinkedItem] = list(plates[:_PLATES_NAMED])

    if len(plates) > _PLATES_NAMED:
        named.append(f"{len(plates) - _PLATES_NAMED:,} more")

    detail = t"{named}."

    return Words(
        sentence=t"Confirmed the estimates of {number} of {model}",
        detail=detail,
        items=(_own(model, t"{_who(actor)} confirmed the estimates of {number}", detail),),
    )


_SHAPE_ANSWERS = {
    ShapeAnswer.YES: "Yes.",
    ShapeAnswer.NO: "No.",
    ShapeAnswer.UNKNOWN: "I don't know.",
}


def shape_answered(
    actor: Actor,
    model: LinkedItem,
    plate: LinkedItem,
    answer: ShapeAnswer,
    *,
    is_about_slicer: bool,
    is_old_now: bool,
) -> Words:
    """``is_about_slicer`` False: the figures were typed, or are those of a print."""
    question = (
        "Is this the shape you sliced?"
        if is_about_slicer
        else "Is this the shape these figures are for?"
    )
    detail = f"{_SHAPE_ANSWERS[answer]} {_OLD_NOW}" if is_old_now else _SHAPE_ANSWERS[answer]

    return Words(
        sentence=t'Answered "{question}" for {plate} of {model}',
        detail=detail,
        items=(_own(model, t'{_who(actor)} answered "{question}" for {plate}', detail),),
    )


def project_replaced(
    model: LinkedItem, new: LinkedItem, old: LinkedItem, saved_later_on: Moment | None
) -> Words:
    """Filamentry decided it. ``saved_later_on`` None: by something else than the save date."""
    detail: Wording = t"Was {old}."

    if saved_later_on is not None:
        day = saved_later_on.day
        detail = t"{detail} Saved later, on {f'{day.day} {day:%B} {day.year}'}."

    return Words(
        sentence=t"{new} is the project of {model} now",
        detail=detail,
        items=(_own(model, t"{new} is its project now", detail),),
    )


def estimate_chosen(
    actor: Actor, model: LinkedItem, change: PlateChange, source: Provenance
) -> Words:
    detail = _old_to_new(change)

    if source is Provenance.SLICER:
        whose = "the slicer's"
    elif source is Provenance.MANUAL:
        whose = "your own"
    else:
        # Of another origin, such as earlier prints.
        whose = "other"

    return Words(
        sentence=t"Chose {whose} figures for {change.plate} of {model}",
        detail=detail,
        items=(_own(model, t"{_who(actor)} chose {whose} figures for {change.plate}", detail),),
    )


def file_attached(
    actor: Actor,
    model: LinkedItem,
    file_name: str,
    figures: Sequence[PlateFigures],
    *,
    contents: Sequence[PlateChange],
) -> Words:
    """``figures``: every plate the file is attached to.

    ``contents``: what the file also changed about what plates print, in the same entry.
    """
    file = NamePart(file_name)
    plates = [one.plate for one in figures]
    is_one_plate = len({plate.id for plate in [*plates, *(one.plate for one in contents)]}) == 1
    detail = _one_after_the_other(
        [
            *(_figures_line(one, names_plate=not is_one_plate) for one in figures),
            *(_old_to_new(one) if is_one_plate else _of_plate(one) for one in contents),
        ]
    )

    return Words(
        sentence=t"Attached {file} to {plates} of {model}",
        detail=detail,
        items=(_own(model, t"{_who(actor)} attached {file} to {plates}", detail),),
    )


# --- The watched folder -------------------------------------------------------------------------


def models_added(models: Sequence[LinkedItem]) -> Words:
    """``models`` have the words of their own history, from ``library.added_model_item``."""
    return Words(
        sentence=t"Added {counted(len(models), 'model')}",
        detail=t"{[replace(model, sentence=None, detail=None) for model in models]}",
        items=tuple(models),
    )


def files_found(folder: str, names: Sequence[str]) -> Words:
    return Words(
        sentence=t"Found {counted(len(names), 'new file')} in {NamePart(folder)}",
        detail=t"{[NamePart(name) for name in names]}",
    )


def file_found_elsewhere(
    actor: Actor, model: LinkedItem | None, file_name: str, *, old_path: str, new_path: str
) -> Words:
    """The owner moved or renamed it in the folder, and the app follows."""
    file = NamePart(file_name)
    detail = t"{old_path} to {new_path}"
    own = (
        ()
        if model is None
        else (_own(model, t"{_who(actor)} found {file} in a new place", detail),)
    )

    return Words(sentence=t"Found {file} in a new place", detail=detail, items=own)


def file_place_set(
    actor: Actor, model: LinkedItem | None, file_name: str, *, old_path: str, new_path: str
) -> Words:
    """The owner said where a missing file is now."""
    file = NamePart(file_name)
    detail = t"{old_path} to {new_path}"
    own = (
        () if model is None else (_own(model, t"{_who(actor)} set a new place for {file}", detail),)
    )

    return Words(sentence=t"Set a new place for {file}", detail=detail, items=own)


def file_forgotten(actor: Actor, model: LinkedItem | None, file_name: str) -> Words:
    file = NamePart(file_name)

    if model is None:
        return Words(sentence=t"Forgot {file}")

    return Words(
        sentence=t"Forgot {file} of {model}",
        items=(_own(model, t"{_who(actor)} forgot {file}", None),),
    )


def folder_out_of_reach(folder: str) -> Words:
    return Words(
        sentence=t"Couldn't reach the folder {NamePart(folder)}", detail="Its models stay."
    )


def folder_reached_again(folder: str) -> Words:
    return Words(sentence=t"Reached the folder {NamePart(folder)} again")


_COPIES_STAY = "Files that were copied stay."


def folder_confirmed(folder: str, subfolder: str | None = None) -> Words:
    """``subfolder``: a share inside the watched folder, by its place in it."""
    name = NamePart(folder)
    what = t"{NamePart(subfolder)} in {name}" if subfolder else t"{name}"

    return Words(sentence=t"Confirmed the folder {what} on another disk", detail=_COPIES_STAY)


def subfolder_gone(folder: str, subfolder: str) -> Words:
    return Words(
        sentence=t"Confirmed that the folder {NamePart(subfolder)} in {NamePart(folder)} is gone",
        detail=_COPIES_STAY,
    )


def subfolder_emptied(folder: str, subfolder: str) -> Words:
    return Words(
        sentence=t"Confirmed that the folder {NamePart(subfolder)} in {NamePart(folder)} is empty",
        detail=_COPIES_STAY,
    )
