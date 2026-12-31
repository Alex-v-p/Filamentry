"""Every sentence the AI module writes into the history, in one place.

Each one reads like its row in docs/design/D9.md, "What is written down". They are stored for good,
so a change here only changes new entries. What has no row of its own is marked "No row in D9" and
uses the closest one that does. What stands between the braces is data.

``in_model`` is for the history of the model itself, which starts with who did it: ``history.py``
puts that in front ("You accepted the description").
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from string.templatelib import Template
from typing import Any

from filamentry.activity.contracts import (
    AcceptedTagPart,
    LinkedItem,
    SuggestedTagPart,
    Wording,
)
from filamentry.activity.sentences import counted, moment
from filamentry.ai.contracts import DetectionKind, Feature, Sensitivity
from filamentry.ai.detection_rules import TrialFigures


@dataclass(frozen=True)
class Words:
    """The sentence of an entry and the line under it."""

    sentence: Wording
    detail: Wording | None = None
    # Without the name of the model; empty when the sentence doesn't mention it.
    in_model: Wording | None = None


# --- Runs ---------------------------------------------------------------------------------------

TASKS = {
    Feature.ASK: "Written answer",
    Feature.TAGS: "Suggest tags",
    Feature.SUMMARIES: "Suggest a description",
    Feature.MEANING: "Compare models for search by meaning",
}


def run_requested(feature: Feature, models: Sequence[LinkedItem]) -> Words:
    """The title of the group. Never holds the question or the answer."""
    if feature is Feature.MEANING:
        # No row in D9 for the background comparison.
        search = "search by meaning"

        return Words(sentence=t"Started comparing models for {search}")

    if feature is Feature.ASK or not models:
        a_question = "a question"

        return Words(sentence=t"Asked AI {a_question}")

    whom = t"{models[0]}" if len(models) == 1 else t"{len(models):,} models"

    if feature is Feature.TAGS:
        return Words(
            sentence=t"Asked for tag suggestions for {whom}", in_model="Asked for tag suggestions"
        )

    what = "a description" if len(models) == 1 else "descriptions"

    return Words(sentence=t"Asked for {what} of {whom}", in_model="Asked for a description")


def run_cancelled(feature: Feature, reason: str | None = None) -> Words:
    return _task("Cancelled", feature, reason)


def run_failed(feature: Feature, reason: str | None) -> Words:
    return _task("Couldn't finish", feature, reason)


def run_retried(feature: Feature) -> Words:
    task = "an AI task"

    return Words(sentence=t"Tried {task} again", detail=f"{TASKS[feature]}.")


def _task(verb: str, feature: Feature, reason: str | None) -> Words:
    detail = f"{TASKS[feature]}." if reason is None else f"{TASKS[feature]}. {reason}"

    return Words(sentence=t"{verb} an AI task", detail=detail)


# --- Suggestions --------------------------------------------------------------------------------

# What the model was told about, by the names of ``suggestions.model_data``.
_BASIS = {
    "name": "name",
    "description": "description",
    "notes": "notes",
    "tags": "tags",
    "aliases": "other names",
    "collections": "collections",
    "parts": "parts",
    "prints_with_unknown_parts": "prints",
}


def _based_on(fields: Sequence[str]) -> Template | None:
    known = [word for field, word in _BASIS.items() if field in fields]

    return t"Based on its {known}." if known else None


# A step leaves out what the title of its group names already. In a group for several models the
# title only has their number: then ``model`` is given, and the step names it.


def _step(step: Wording, model: LinkedItem | None, *, word: str, detail: Wording | None) -> Words:
    """``word`` stands before the name of the model: "for", "of" or "to"."""
    if model is None:
        return Words(sentence=step, detail=detail)

    return Words(sentence=t"{step} {word} {model}", detail=detail, in_model=step)


def tags_suggested(
    tags: Sequence[str], fields: Sequence[str], model: LinkedItem | None = None
) -> Words:
    word = "tag" if len(tags) == 1 else "tags"
    suggested = [SuggestedTagPart(tag) for tag in tags]

    return _step(t"Suggested the {word} {suggested}", model, word="for", detail=_based_on(fields))


def description_suggested(fields: Sequence[str], model: LinkedItem | None = None) -> Words:
    """Also for a summary, which comes with it: No row in D9."""
    what = "a description"

    return _step(t"Suggested {what}", model, word="of", detail=_based_on(fields))


def _not_again(tag: str) -> str:
    return f"{tag[:1].upper()}{tag[1:]} won't be suggested again for this model."


def tag_accepted(tag: str, model: LinkedItem | None = None) -> Words:
    return _step(t"Accepted {AcceptedTagPart(tag)}", model, word="for", detail=None)


def tag_accepted_that_was_there(tag: str, existing: str, model: LinkedItem | None = None) -> Words:
    """``existing`` is how the model has it: the same tag, perhaps in another spelling."""
    return _step(
        t"Accepted {AcceptedTagPart(tag)}",
        model,
        word="for",
        detail=_had_already(existing),
    )


def _had_already(existing: str) -> str:
    return f'It already had the tag "{existing}".'


def already_has(existing: str) -> str:
    """The message that the page shows after such an acceptance."""
    return f"It already has “{existing}”."


def tag_changed_and_accepted(
    tag: str, suggested: str, model: LinkedItem | None = None, *, existing: str | None = None
) -> Words:
    """The owner made another tag of it. ``existing``: how the model had that one already."""
    accepted = t"Accepted {AcceptedTagPart(tag)}"
    rejected = t"rejected {SuggestedTagPart(suggested)}"
    short = t"{accepted}, {rejected}"
    was_there = "" if existing is None else f"{_had_already(existing)} "

    return Words(
        sentence=short if model is None else t"{accepted} for {model}, {rejected}",
        detail=f"{was_there}{_not_again(suggested)}",
        in_model=short,
    )


def tag_rejected(tag: str, model: LinkedItem | None = None) -> Words:
    return _step(t"Rejected {SuggestedTagPart(tag)}", model, word="for", detail=_not_again(tag))


def tag_added(tag: str, model: LinkedItem | None = None) -> Words:
    """What the app did after the owner accepted it."""
    return _step(t"Added the tag {AcceptedTagPart(tag)}", model, word="to", detail=None)


def description_added(model: LinkedItem | None = None) -> Words:
    """What the app did after the owner accepted it."""
    what = "the description"

    return _step(t"Added {what}", model, word="of", detail=None)


def tag_added_by_ai(model: LinkedItem, tag: str, fields: Sequence[str]) -> Words:
    allowed = "Added by AI without asking, as you allowed."
    basis = _based_on(fields)

    return Words(
        sentence=t'Added the tag "{tag}" to {model}',
        detail=allowed if basis is None else t"{allowed} {basis}",
        in_model=t'Added the tag "{tag}"',
    )


def description_accepted(*, edited: bool, model: LinkedItem | None = None) -> Words:
    """Also for a summary: No row in D9."""
    what = "the description"
    detail = "Suggested by AI. Edited by you." if edited else "Suggested by AI, accepted by you."

    return _step(t"Accepted {what}", model, word="of", detail=detail)


def description_rejected(model: LinkedItem | None = None) -> Words:
    what = "the description"

    return _step(t"Rejected {what}", model, word="of", detail=None)


def tags_line(before: Sequence[str], after: Sequence[str]) -> str:
    return f"Tags: {', '.join(before) or 'none'} to {', '.join(after) or 'none'}."


def the_tag(model: LinkedItem, tag: str) -> Template:
    """After "Undid"."""
    return t'the tag "{tag}" on {model}'


def undid_the_tag(tag: str) -> Template:
    return t'Undid the tag "{tag}"'


def tag_undone(model: LinkedItem, tag: str, change: str, accepted_at: datetime) -> Words:
    """The undo in the message after accepting. Its entry reads like that of any other undo."""
    return Words(
        sentence=t"Undid {the_tag(model, tag)}",
        detail=f"{change} Undoes the entry of {moment(accepted_at)}.",
        in_model=undid_the_tag(tag),
    )


def tag_removed(
    model: LinkedItem, tag: str, *, before: Sequence[str], after: Sequence[str]
) -> Words:
    """Taking back a tag that was changed since it was accepted, reads as removing it."""
    return Words(
        sentence=t'Removed the tag "{tag}" from {model}',
        detail=tags_line(before, after),
        in_model=t'Removed the tag "{tag}"',
    )


# --- Settings -----------------------------------------------------------------------------------

SETTINGS = {
    "enabled": "Use AI",
    "ask_enabled": "Written answers",
    "tags_enabled": "Suggested tags",
    "summaries_enabled": "Model summaries",
    "detection_enabled": "Watch my prints",
    "auto_generate": "Suggest tags for new models",
    "auto_accept_tags": "Accept AI tags by themselves",
    "queue_limit": "Waiting jobs",
    "run_timeout_s": "Give up after",
    "background_expiry_s": "Drop after",
    "detection_sensitivity": "Sensitivity",
    "detection_persistence_s": "How long it must last",
    "meaning_on": "Search by meaning",
    "sample_ai_on": "Sample AI",
}

_SENSITIVITY = {
    Sensitivity.LOW: "Low",
    Sensitivity.NORMAL: "Medium",
    Sensitivity.HIGH: "High",
}


def _seconds(seconds: int) -> str:
    if seconds >= 3600 and seconds % 3600 == 0:
        return f"{seconds // 3600:,} h"

    if seconds >= 60 and seconds % 60 == 0:
        return f"{seconds // 60:,} min"

    return f"{seconds:,} s"


def _setting_value(name: str, value: Any) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"

    if name == "detection_sensitivity":
        return _SENSITIVITY[Sensitivity(value)]

    return _seconds(value) if name.endswith("_s") else f"{value:,}"


def _change_of(name: str, change: Mapping[str, Any]) -> str:
    return f"{_setting_value(name, change['from'])} to {_setting_value(name, change['to'])}."


def settings_lines(changes: Mapping[str, Mapping[str, Any]]) -> str:
    """Each setting by its name: "Waiting jobs 60 to 50."."""
    return " ".join(f"{SETTINGS[name]} {_change_of(name, one)}" for name, one in changes.items())


def settings_changed(changes: dict[str, dict[str, Any]]) -> Words:
    """``changes`` has the old and the new value per setting, and at least one."""
    if len(changes) > 1:
        return Words(sentence=t"Changed {len(changes)} settings", detail=settings_lines(changes))

    ((name, one),) = changes.items()
    value = _change_of(name, one)
    now = one["to"]
    line = value[:1].upper() + value[1:]

    if not isinstance(now, bool):
        return Words(sentence=t'Changed "{SETTINGS[name]}"', detail=line)

    if name == "auto_accept_tags" and not now:
        line = f"{line} Tags that were added before stay."

    return Words(
        sentence=t'Turned "{SETTINGS[name]}" {_setting_value(name, now)}',
        detail=line,
    )


# --- Camera detection ---------------------------------------------------------------------------

_FOUND = {
    DetectionKind.LOOSE_STRANDS: "possible loose strands",
    DetectionKind.LIFTED_CORNER: "a possible lifted corner",
    DetectionKind.PART_MOVED: "a possible part off the bed",
}


def problem_found(
    kind: DetectionKind,
    print_item: LinkedItem,
    *,
    found_by: str,
    picture_count: int,
    simulated: bool,
) -> Words:
    what = _FOUND[kind]
    picture = "simulated picture" if simulated else "picture"
    pictures = f"one {picture}" if picture_count == 1 else counted(picture_count, picture)

    return Words(
        # A print that the printer gave no name can only be left out.
        sentence=t"Found {what} on {print_item}" if print_item.name else t"Found {what}",
        detail=(
            f"Found by: {found_by}, in {pictures}. "
            "The print result and your filament are unchanged."
        ),
        in_model=t"Found {what}",
    )


def trial_started(picture_count: int) -> Words:
    return Words(sentence=t"Started a trial with {counted(picture_count, 'picture')}")


def trial_deleted() -> Words:
    trial = "a trial"

    return Words(sentence=t"Deleted {trial}")


def trial_failed(reason: str) -> Words:
    return _trial_ended("Couldn't finish", reason)


def trial_finished(figures: TrialFigures) -> Words:
    """What there was nothing to measure on is said in words, never as 0."""
    if figures.episodes:
        found = figures.episodes - figures.episodes_without_alarm
        lines = [f"Failures found: {found:,} of {figures.episodes:,}."]
    else:
        lines = ["No failure in these pictures."]

    if figures.fine_hours > 0:
        lines.append(f"False alarms in {_hours(figures.fine_hours)}: {figures.false_alarms:,}.")
    else:
        lines.append("No pictures without a failure.")

    if figures.frames_not_checked:
        lines.append(f"Not checked: {counted(figures.frames_not_checked, 'picture')}.")

    return _trial_ended("Finished", " ".join(lines))


def _trial_ended(verb: str, detail: str) -> Words:
    return Words(sentence=t"{verb} the trial", detail=detail)


def _hours(hours: float) -> str:
    """``4 h 30 min``, ``30 s``."""
    seconds = round(hours * 3600)

    if seconds < 60:
        return f"{seconds} s"

    whole_hours, minutes = divmod(round(seconds / 60), 60)
    parts = [f"{whole_hours:,} h" if whole_hours else "", f"{minutes} min" if minutes else ""]

    return " ".join(part for part in parts if part)
