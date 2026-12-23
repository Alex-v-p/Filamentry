"""Every sentence the library writes into the history, in one place.

Each one reads like its row in docs/design/D9.md, "What is written down". What stands between the
braces is data; see ``activity/sentences.py``.

A model's own history shows the same sentence, starting with who did it and without the name of the
model ("You added a note"). ``records.log`` makes that from the sentence. ``in_model`` holds other
words for it, where leaving out the name would not read well or says too much.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from string.templatelib import Template
from typing import Any
from uuid import UUID

from filamentry.activity.contracts import (
    AcceptedTagPart,
    LinkedItem,
    NamePart,
    SuggestedTagPart,
    Wording,
)
from filamentry.activity.sentences import amount, counted, old_to_new, shortened
from filamentry.library.contracts import FitResult, PartKind, PrintOutcome


@dataclass(frozen=True)
class Words:
    """The sentence of an entry and the line under it."""

    sentence: Wording
    detail: Wording | None = None
    # Per model: the words of its own history are made from these instead.
    in_model: Mapping[UUID, Words] = field(default_factory=dict)


FIT_WORDS = {
    FitResult.UNTESTED: "Not checked",
    FitResult.FIT_CONFIRMED: "Fits",
    FitResult.POOR_FIT: "Poor fit",
    FitResult.FAILED: "Print failed",
}

KIND_WORDS = {
    PartKind.NEEDED: "Needed",
    PartKind.OPTIONAL: "Optional",
    PartKind.TEST: "Test print",
}

OUTCOME_WORDS = {
    PrintOutcome.SUCCESS: "Good",
    PrintOutcome.FAILED: "Failed",
    PrintOutcome.CANCELLED: "Cancelled",
    PrintOutcome.UNKNOWN: "Result unknown",
}


# --- Helpers ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class FieldChange:
    """One changed value, in the words the owner knows. ``name`` is what the field is called."""

    name: str
    old: str | None
    new: str | None
    # How "there is no value" reads: a maker is unknown, but a note is simply not there.
    absent: str = "none"

    @property
    def is_own_text(self) -> bool:
        """What the owner wrote themselves stands between quotes (D9)."""
        return self.name in ("note", "description")


# What each field is called in the history, and how it reads when there is nothing in it.
_FIELD_WORDS = {
    "name": ("name", "none"),
    "description": ("description", "none"),
    "creator": ("maker", "unknown"),
    "origin": ("source", "unknown"),
    "licence": ("licence", "unknown"),
    "attribution": ("credit line", "none"),
    "notes": ("note", "none"),
    "aliases": ("other names", "none"),
    "collections": ("collections", "none"),
    "tags": ("tags", "none"),
    "filaments": ("material", "unknown"),
    "size": ("measured size", "unknown"),
    "label": ("name", "none"),
    "url": ("link", "none"),
}


def field_change(field: str, values: Mapping[str, Any]) -> FieldChange:
    """``values`` is one entry of the ``changes`` of an event."""

    def text(value: str | list[str] | None) -> str | None:
        return (", ".join(value) if isinstance(value, list) else value) or None

    name, absent = _FIELD_WORDS[field]

    return FieldChange(name, text(values["from"]), text(values["to"]), absent)


def taken_back(changes: Mapping[str, Mapping[str, Any]]) -> Template | None:
    """What an undo does to the values: "Name Cable comb to Comb." None: not in a few words."""
    lines = [
        field_change(field, {"from": values["to"], "to": values["from"]})
        for field, values in changes.items()
        if field in _FIELD_WORDS
        and all(isinstance(values[side], str | list | None) for side in ("from", "to"))
    ]

    return _per_field(lines) if lines else None


def _on_one_line(text: str) -> str:
    return shortened(" ".join(text.split()))


def _full_stop(text: str) -> str:
    return "" if text.endswith((".", "!", "?", "…")) else "."


def _value(value: str | None, change: FieldChange) -> str:
    if value is None:
        return change.absent

    text = _on_one_line(value)

    return f'"{text}"' if change.is_own_text else text


def _values(change: FieldChange) -> Template:
    """``Garden to Outdoor.``"""
    old = _value(change.old, change)
    new = _value(change.new, change)

    return t"{old} to {new}{_full_stop(new)}"


def _only_value(change: FieldChange) -> Template:
    """The same as a line of its own, so it starts with a capital."""
    if change.old is None:
        new = _value(change.new, change)

        return t"{change.absent.capitalize()} to {new}{_full_stop(new)}"

    return _values(change)


def _per_field(changes: Sequence[FieldChange]) -> Template:
    """``Maker a to b. Note "c" to "d".``"""
    lines = t""

    for position, change in enumerate(changes):
        space = " " if position else ""
        lines = t"{lines}{space}{change.name.capitalize()} {_values(change)}"

    return lines


def _tags(labels: Sequence[str]) -> Template:
    """``the tag "desk"``, ``the tags "desk" and "cable"``."""
    word = "tag" if len(labels) == 1 else "tags"
    quoted = [f'"{label}"' for label in labels]

    return t"the {word} {quoted}"


def _joined(labels: Sequence[str], absent: str) -> str:
    return ", ".join(labels) or absent


def piece(model: LinkedItem, part: LinkedItem | None) -> Wording:
    """What a revision belongs to. A simple model never mentions its only part."""
    return t"{model}" if part is None else t"{part} in {model}"


# --- Models -------------------------------------------------------------------------------------


def model_added(model: LinkedItem, *, file_name: str | None, has_link: bool) -> Words:
    detail: Wording | None = None

    if file_name is not None:
        # A model that was just added has its one part, and nothing was sliced yet.
        detail = t"From {NamePart(file_name)}. 1 part, no estimate yet."
    elif has_link:
        detail = "From a link, no file yet."

    return Words(sentence=t"Added {model}", detail=detail)


def model_renamed(model: LinkedItem, old_name: str) -> Words:
    # With the old name as well, "renamed Comb to it" would not say what it became.
    in_model = Words(sentence=t"Renamed it to {NamePart(model.name or '')}")

    return Words(sentence=t"Renamed {NamePart(old_name)} to {model}", in_model={model.id: in_model})


def model_field_changed(model: LinkedItem, change: FieldChange) -> Words:
    """The note, the description, the maker and so on."""
    if change.old is None:
        sentence = t"Added a {change.name} to {model}"

        if not change.is_own_text:
            sentence = t"Added the {change.name} of {model}"
    elif change.new is None:
        sentence = t"Removed the {change.name} of {model}"
    else:
        sentence = t"Changed the {change.name} of {model}"

    return Words(sentence=sentence, detail=_only_value(change))


def model_details_changed(model: LinkedItem, changes: Sequence[FieldChange]) -> Words:
    return Words(sentence=t"Changed {len(changes)} details of {model}", detail=_per_field(changes))


def model_favourited(model: LinkedItem, favourite: bool) -> Words:
    return Words(
        sentence=t"Added {model} to favourites" if favourite else t"Removed {model} from favourites"
    )


def model_archived(model: LinkedItem, archived: bool) -> Words:
    if archived:
        return Words(sentence=t"Archived {model}")

    return Words(sentence=t"Put back {model}", in_model={model.id: Words(sentence="Put it back")})


# --- Tags ---------------------------------------------------------------------------------------


def _tags_sentence(target: Wording, added: Sequence[str], removed: Sequence[str]) -> Template:
    if not removed:
        return t"Added {_tags(added)} to {target}"

    if not added:
        return t"Removed {_tags(removed)} from {target}"

    return t"Changed the tags of {target}"


def tags_changed(
    model: LinkedItem,
    added: Sequence[str],
    removed: Sequence[str],
    *,
    before: Sequence[str],
    after: Sequence[str],
) -> Words:
    old = _joined(before, "none")
    new = _joined(after, "none")

    return Words(
        sentence=_tags_sentence(t"{model}", added, removed),
        detail=t"Tags: {old} to {new}.",
    )


def tags_of_several_changed(
    models: Sequence[LinkedItem],
    added: Sequence[str],
    removed: Sequence[str],
    in_model: Mapping[UUID, Words],
) -> Words:
    return Words(
        sentence=_tags_sentence(counted(len(models), "model"), added, removed),
        detail=t"{list(models)}",
        in_model=in_model,
    )


def tag_kept(model: LinkedItem, label: str, kept: bool) -> Words:
    if kept:
        return Words(sentence=t'Kept the tag "{label}" of {model} as your own')

    return Words(sentence=t'Stopped keeping the tag "{label}" of {model} as your own')


def tag_suggested(model: LinkedItem, label: str) -> Words:
    """By a fixed rule. What AI suggests is written down by the AI module."""
    return Words(
        sentence=t"Suggested the tag {SuggestedTagPart(label)} for {model}",
        detail="From a fixed rule, without AI.",
    )


def tag_accepted(model: LinkedItem, label: str) -> Words:
    return Words(sentence=t"Accepted {AcceptedTagPart(label)} for {model}")


def tag_accepted_that_was_there(model: LinkedItem, label: str, existing: str) -> Words:
    """``existing`` is how the model has it: the same tag, perhaps in another spelling."""
    return Words(
        sentence=t"Accepted {AcceptedTagPart(label)} for {model}",
        detail=f'It already had the tag "{existing}".',
    )


def tag_rejected(model: LinkedItem, label: str) -> Words:
    return Words(
        sentence=t"Rejected {SuggestedTagPart(label)} for {model}",
        detail=t"{label[:1].upper()}{label[1:]} won't be suggested again for this model.",
    )


# --- Collections --------------------------------------------------------------------------------


def _collections_sentence(
    target: Wording, added: Sequence[LinkedItem], removed: Sequence[LinkedItem]
) -> Template:
    if not removed:
        return t"Added {target} to {list(added)}"

    if not added:
        return t"Removed {target} from {list(removed)}"

    return t"Changed the collections of {target}"


def collections_changed(
    model: LinkedItem,
    added: Sequence[LinkedItem],
    removed: Sequence[LinkedItem],
    change: FieldChange,
) -> Words:
    return Words(
        sentence=_collections_sentence(t"{model}", added, removed),
        # With only one of the two, the sentence says everything.
        detail=_only_value(change) if added and removed else None,
    )


def collections_of_several_changed(
    models: Sequence[LinkedItem],
    added: Sequence[LinkedItem],
    removed: Sequence[LinkedItem],
    in_model: Mapping[UUID, Words],
) -> Words:
    return Words(
        sentence=_collections_sentence(counted(len(models), "model"), added, removed),
        detail=t"{list(models)}",
        in_model=in_model,
    )


def models_favourited(models: Sequence[LinkedItem], favourite: bool) -> Words:
    several = counted(len(models), "model")

    return Words(
        sentence=t"Added {several} to favourites"
        if favourite
        else t"Removed {several} from favourites",
        detail=t"{list(models)}",
        in_model={model.id: model_favourited(model, favourite) for model in models},
    )


def models_archived(models: Sequence[LinkedItem], archived: bool) -> Words:
    several = counted(len(models), "model")

    return Words(
        sentence=t"Archived {several}" if archived else t"Put back {several}",
        detail=t"{list(models)}",
        in_model={
            model.id: model_archived(model, archived).in_model.get(
                model.id, model_archived(model, archived)
            )
            for model in models
        },
    )


def model_deleted(model: LinkedItem, prints: int) -> Words:
    stays = f"{counted(prints, 'print')} and the filament used stay in the history."

    return Words(sentence=t"Deleted {model}", detail=stays if prints else None)


# --- Collections, tags and searches themselves --------------------------------------------------


def named_added(thing: LinkedItem) -> Words:
    """``thing`` is a collection or a tag."""
    return Words(sentence=t"Added the {thing.kind} {thing}")


def named_renamed(thing: LinkedItem, old_name: str) -> Words:
    new_name = thing.name or ""

    return Words(
        sentence=t"Renamed the {thing.kind} {thing}",
        detail=t"{old_name} to {new_name}{_full_stop(new_name)}",
    )


def named_merged(thing: LinkedItem, into: LinkedItem, models: int) -> Words:
    return Words(
        sentence=t"Merged {thing} into {into}", detail=f"{counted(models, 'model')} changed."
    )


def named_deleted(thing: LinkedItem, models: int) -> Words:
    stay = "stays" if models == 1 else "stay"

    return Words(
        sentence=t"Deleted the {thing.kind} {thing}",
        detail=f"{counted(models, 'model')} {stay}." if models else None,
    )


def search_saved(name: str) -> Words:
    return Words(sentence=t"Saved the search {NamePart(name)}")


def search_changed(name: str) -> Words:
    return Words(sentence=t"Changed the search {NamePart(name)}")


def search_renamed(old_name: str, name: str) -> Words:
    return Words(
        sentence=t"Renamed the search {NamePart(name)}",
        detail=t"{old_name} to {name}{_full_stop(name)}",
    )


def search_deleted(name: str) -> Words:
    return Words(sentence=t"Deleted the search {NamePart(name)}")


# --- Links and files ----------------------------------------------------------------------------


def link_added(model: LinkedItem, url: str) -> Words:
    # No full stop after an address: it would read as a part of it.
    return Words(sentence=t"Added a link to {model}", detail=url)


def link_changed(model: LinkedItem, *, urls: tuple[str, str], label: FieldChange | None) -> Words:
    old_url, new_url = urls
    address = t"{old_url} to {new_url}"

    if label is None:
        detail = address
    elif old_url == new_url:
        detail = _per_field([label])
    else:
        detail = t"{_per_field([label])} {address}"

    return Words(sentence=t"Changed the link of {model}", detail=detail)


def link_removed(model: LinkedItem, url: str) -> Words:
    return Words(sentence=t"Removed the link of {model}", detail=url)


def file_added(model: LinkedItem, file_name: str) -> Words:
    return Words(sentence=t"Added {NamePart(file_name)} to {model}")


def file_missing(file_name: str) -> Words:
    return Words(
        sentence=t"Couldn't find {NamePart(file_name)}", detail="It is no longer in its folder."
    )


def file_returned(file_name: str) -> Words:
    return Words(sentence=t"Found {NamePart(file_name)} again")


# --- Parts --------------------------------------------------------------------------------------


def part_added(model: LinkedItem, part: LinkedItem, first_part: LinkedItem | None) -> Words:
    """``first_part`` is the model's only part so far, when it got its name on the way."""
    return Words(
        sentence=t"Added the part {part} to {model}",
        detail=None
        if first_part is None
        else t"The part it already had is now called {first_part}.",
    )


def part_renamed(model: LinkedItem, part: LinkedItem, old_name: str | None) -> Words:
    if old_name is None:
        return Words(sentence=t"Gave the first part of {model} the name {part}")

    return Words(sentence=t"Renamed the part {NamePart(old_name)} to {part} in {model}")


def part_quantity_changed(part: LinkedItem, change: FieldChange) -> Words:
    """``part`` is the model itself when its only part has no name."""
    detail = _only_value(change)
    # Leaving out the name takes more than one word here: never "how many it are needed".
    own_words = Words(sentence="Changed how many are needed", detail=detail)

    return Words(
        sentence=t"Changed how many {part} are needed",
        detail=detail,
        in_model={part.id: own_words} if part.kind == "model" else {},
    )


def part_purpose_changed(part: LinkedItem, change: FieldChange) -> Words:
    """``part`` is the model itself when its only part has no name."""
    return Words(sentence=t"Changed the purpose of {part}", detail=_only_value(change))


def part_archived(model: LinkedItem, part: LinkedItem, archived: bool) -> Words:
    return Words(
        sentence=t"Removed the part {part} from {model}"
        if archived
        else t"Brought back the part {part} of {model}"
    )


def part_details_changed(part: LinkedItem, changes: Sequence[FieldChange]) -> Words:
    """``part`` is the model itself when its only part has no name."""
    return Words(sentence=t"Changed {len(changes)} details of {part}", detail=_per_field(changes))


def parts_reordered(model: LinkedItem, parts: Sequence[LinkedItem]) -> Words:
    return Words(
        sentence=t"Changed the order of the parts of {model}", detail=t"Now {list(parts)}."
    )


@dataclass(frozen=True)
class MoveEffects:
    """What else changed when revisions moved to another part."""

    # The old and the new name of each revision whose name was taken there.
    renamed: Sequence[tuple[str, str]] = ()
    # The moved revision that is now the one in use there.
    in_use: str | None = None
    # The moved revision that was in use, while the other part has its own.
    no_longer_in_use: str | None = None


def _move_lines(target: LinkedItem, effects: MoveEffects) -> list[Template]:
    lines = [t"Revision {old} is now called {new}." for old, new in effects.renamed]

    if effects.in_use is not None:
        lines.append(t"Revision {effects.in_use} is now the one in use in {target}.")

    if effects.no_longer_in_use is not None:
        lines.append(t"Revision {effects.no_longer_in_use} is no longer in use.")

    return lines


def _one_after_the_other(lines: Sequence[Template]) -> Template | None:
    if not lines:
        return None

    first, *others = lines
    text = first

    for line in others:
        text = t"{text} {line}"

    return text


def parts_merged(part: LinkedItem, into: LinkedItem, effects: MoveEffects) -> Words:
    return Words(
        sentence=t"Merged {part} into {into}",
        detail=_one_after_the_other(_move_lines(into, effects)),
    )


def part_split(part: LinkedItem, new_part: LinkedItem, moved: int, effects: MoveEffects) -> Words:
    lines = [
        t"{counted(moved, 'revision')} moved to {new_part}.",
        *_move_lines(new_part, effects),
    ]

    return Words(sentence=t"Split {part}", detail=_one_after_the_other(lines))


# --- Revisions and fit --------------------------------------------------------------------------


def revision_added(owner: Wording, label: str, notes: str | None, fit: FitResult) -> Words:
    """The line under it says what changed, in the words of the owner's note."""
    note = _on_one_line(notes or "")
    detail: Wording | None = t"{note}{_full_stop(note)}" if note else None

    if fit is not FitResult.UNTESTED:
        verdict = f"{FIT_WORDS[fit]}."
        detail = verdict if detail is None else t"{detail} {verdict}"

    return Words(sentence=t"Added revision {label} to {owner}", detail=detail)


def revision_renamed(owner: Wording, old: str, new: str) -> Words:
    return Words(
        sentence=t"Renamed revision {old} of {owner} to {new}", detail=t"{old_to_new(old, new)}."
    )


def revision_note_changed(owner: Wording, label: str, change: FieldChange) -> Words:
    if change.old is None:
        sentence = t"Added a note to revision {label} of {owner}"
    elif change.new is None:
        sentence = t"Removed the note of revision {label} of {owner}"
    else:
        sentence = t"Changed the note of revision {label} of {owner}"

    return Words(sentence=sentence, detail=_only_value(change))


def revision_archived(owner: Wording, label: str, archived: bool, *, was_in_use: bool) -> Words:
    """The owner calls archiving a revision deleting it; the record itself is kept."""
    if not archived:
        return Words(sentence=t"Brought back revision {label} of {owner}")

    return Words(
        sentence=t"Deleted revision {label} of {owner}",
        detail=t"Revision {label} is no longer in use." if was_in_use else None,
    )


def revision_details_changed(owner: Wording, label: str, changes: Sequence[FieldChange]) -> Words:
    return Words(
        sentence=t"Changed {len(changes)} details of revision {label} of {owner}",
        detail=_per_field(changes),
    )


def revision_in_use(owner: Wording, label: str, old_label: str | None) -> Words:
    return Words(
        sentence=t"Set revision {label} of {owner} as in use",
        detail=None if old_label is None else t"Revision {old_label} to revision {label}.",
    )


def revision_not_in_use(owner: Wording, label: str) -> Words:
    return Words(sentence=t"Took revision {label} of {owner} out of use")


def fit_set(owner: Wording, label: str, old: FitResult, new: FitResult) -> Words:
    return Words(
        sentence=t"Set the fit of {owner}, revision {label}",
        detail=t"{old_to_new(FIT_WORDS[old], FIT_WORDS[new])}.",
    )


def fit_noted(
    owner: Wording, label: str, verdict: FitResult, noted_on: date, now: FitResult
) -> Words:
    """A verdict that leaves the fit as it is, such as one with an older date."""
    day = f"{noted_on.day} {noted_on:%B %Y}"

    return Words(
        sentence=t"Added a fit result to {owner}, revision {label}",
        detail=t"{FIT_WORDS[verdict]}, on {day}. The fit stays: {FIT_WORDS[now]}.",
    )


# --- Prints from before the app -----------------------------------------------------------------


def print_logged(
    owner: Wording, label: str, outcome: PrintOutcome, *, grams: Decimal | None, filament: str
) -> Words:
    """The row "logged by hand"."""
    of_what = f" of {filament}" if filament else ""
    used = " Grams unknown." if grams is None else f" {amount(grams)}{of_what}."

    return Words(
        sentence=t"Logged a print of {owner}, revision {label}",
        detail=t"{OUTCOME_WORDS[outcome]}.{used}",
    )
