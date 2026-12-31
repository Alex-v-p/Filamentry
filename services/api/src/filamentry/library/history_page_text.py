"""The sentences about what the page of one model saves; see ``history_text.py``."""

from collections.abc import Sequence
from datetime import datetime

from filamentry.activity.contracts import LinkedItem, NamePart, Wording
from filamentry.activity.sentences import old_to_new
from filamentry.library.contracts import FitResult, RelatedAnswer, SizeUnit
from filamentry.library.history_text import (
    FIT_WORDS,
    FieldChange,
    Words,
    revision_details_changed,
    revision_note_changed,
)

UNIT_WORDS = {
    SizeUnit.MM: "millimetres",
    SizeUnit.CM: "centimetres",
    SizeUnit.INCH: "inches",
    SizeUnit.METRE: "metres",
    SizeUnit.UNKNOWN: "unknown",
}


def fit_saved(
    owner: Wording,
    label: str,
    fit: tuple[FitResult, FitResult],
    details: Sequence[FieldChange],
) -> Words:
    """ "Did it fit?" in one save, with the note and the size that stood on the same form."""
    old, new = fit

    if old is new and details:
        if [one.name for one in details] == ["note"]:
            return revision_note_changed(owner, label, details[0])

        return revision_details_changed(owner, label, details)

    verdict = t"{old_to_new(FIT_WORDS[old], FIT_WORDS[new])}." if old is not new else None

    if verdict is None:
        # Only the print, the day or what was wrong changed.
        return Words(
            sentence=t"Set the fit of {owner}, revision {label}",
            detail=t"{FIT_WORDS[new]}, with other details.",
        )

    if not details:
        return Words(sentence=t"Set the fit of {owner}, revision {label}", detail=verdict)

    more = revision_details_changed(owner, label, details).detail

    return Words(sentence=t"Set the fit of {owner}, revision {label}", detail=t"{verdict} {more}")


def unit_set(
    file_name: str,
    units: tuple[SizeUnit | None, SizeUnit | None],
    *,
    also: Sequence[str],
    size: FieldChange | None,
) -> Words:
    """``also``: the other revisions that got the same unit in this save."""
    old, new = (UNIT_WORDS[one or SizeUnit.UNKNOWN] for one in units)
    detail = t"{old.capitalize()} to {new}."

    if size is not None:
        detail = t"{detail} Measured size {size.old or size.absent} to {size.new or size.absent}."

    if also:
        word = "revision" if len(also) == 1 else "revisions"
        detail = t"{detail} Also for {word} {', '.join(also)}."

    return Words(sentence=t"Set the unit of {NamePart(file_name)}", detail=detail)


def models_related(first: LinkedItem, second: LinkedItem, answer: RelatedAnswer) -> Words:
    if answer is RelatedAnswer.LINKED:
        return Words(sentence=t"Linked {first} and {second}")

    return Words(sentence=t"Kept {first} and {second} apart")


def own_tags_only(model: LinkedItem, is_on: bool) -> Words:
    if is_on:
        return Words(sentence=t'Turned "Keep my own tags" on for {model}', detail="Off to on.")

    return Words(sentence=t'Turned "Keep my own tags" off for {model}', detail="On to off.")


def link_marked(model: LinkedItem, url: str, *, not_working_since: datetime | None) -> Words:
    if not_working_since is not None:
        return Words(sentence=t"Marked the link of {model} as not working", detail=url)

    return Words(sentence=t"Marked the link of {model} as working", detail=url)


def file_renamed(old_name: str, new_name: str) -> Words:
    return Words(sentence=t"Renamed {NamePart(old_name)} to {NamePart(new_name)}")
