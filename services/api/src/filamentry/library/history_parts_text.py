"""The words of the history for what the owner does with several parts at once (D10)."""

from collections.abc import Sequence
from string.templatelib import Template

from filamentry.activity.contracts import LinkedItem, NamePart, Wording
from filamentry.library.history_text import FieldChange, Words

_UNDER_EACH_OTHER = " "


def with_number_needed(detail: Wording | None, needed: int) -> Wording:
    """Merging adds the numbers of both parts."""
    line = f"You need {needed} now."

    return line if detail is None else t"{detail} {line}"


def part_split_by_plate(model: LinkedItem, old_name: str, parts: Sequence[LinkedItem]) -> Words:
    return Words(
        sentence=t"Split the part {NamePart(old_name)} of {model}",
        detail=t"One part per plate: {list(parts)}.",
    )


def parts_edited(model: LinkedItem, lines: Sequence[Template]) -> Words:
    detail = t""

    for position, line in enumerate(lines):
        space = _UNDER_EACH_OTHER if position else ""
        detail = t"{detail}{space}{line}"

    return Words(sentence=t"Changed the parts of {model}", detail=detail)


def field_line(part: LinkedItem, change: FieldChange) -> Template:
    if change.name == "name" and not change.old and change.new:
        return t"{part}: No previous name. Now {change.new}."

    return t"{part}: {change.name} {change.old or change.absent} to {change.new or change.absent}."


def colours_matched(model: LinkedItem, parts: Sequence[LinkedItem]) -> Words:
    """``parts``: those that must look the same from now on."""
    if not parts:
        return Words(sentence=t"The parts of {model} no longer have to look the same")

    return Words(
        sentence=t"Chose which parts of {model} must look the same", detail=t"{list(parts)}."
    )


def cover_chosen(model: LinkedItem, file: LinkedItem | None) -> Words:
    if file is None:
        return Words(sentence=t"Took the chosen picture off {model}")

    return Words(sentence=t"Chose {file} as the picture of {model}")
