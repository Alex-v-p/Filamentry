"""The history entries of camera detection: a problem it found, its settings and saved pictures.

The words are those of docs/design/D9.md, "What is written down".
"""

from collections.abc import Mapping
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    ActivityEvent,
    ActivityOutcome,
    Actor,
    ActorType,
    LinkedItem,
    UndoRule,
)
from filamentry.activity.sentences import change, counted
from filamentry.ai import history, history_text
from filamentry.ai.contracts import DetectionKind, DetectionSource, Sensitivity
from filamentry.ai.models import DetectionSample
from filamentry.library import service as library
from filamentry.printer.contracts import ActiveAttempt

SETTINGS_CHANGED = "ai.detection_changed"
SETTINGS_UNDONE = "ai.detection_undone"
SAVING_TURNED_ON = "detection.saving_turned_on"
SAVING_TURNED_OFF = "detection.saving_turned_off"
SAVING_UNDONE = "detection.saving_undone"
SAVED_PICTURES_DELETED = "detection.saved_pictures_deleted"

# What the undo of either entry about it needs unchanged.
SAVE_NEXT_PRINT = "setting:ai.save_next_print"
PICTURES_DELETED = "pictures_deleted"

_TITLES = {
    "loose_strands": "Possible loose strands",
    "lifted_corner": "Possible lifted corner",
    "part_moved": "Possible part off the bed",
}


def alert_title(kind: str, sample: DetectionSample) -> str:
    """What the alert is called after this picture."""
    return f"{_TITLES[kind]} (sample AI)" if sample.sample_output else _TITLES[kind]


def about(session: Session, attempt: ActiveAttempt) -> tuple[LinkedItem, ...]:
    """The print, and the models on its plate as far as they are known."""
    revisions = library.revision_refs(session, [one.revision_id for one in attempt.contents])
    models = {ref.model_id: ref.model_name for ref in revisions.values()}

    return (
        LinkedItem("attempt", attempt.attempt_id, attempt.label or None),
        *(LinkedItem("model", model_id, name) for model_id, name in models.items()),
    )


def problem_found(
    session: Session,
    attempt: ActiveAttempt,
    kind: DetectionKind,
    evidence: list[DetectionSample],
    *,
    incident_id: UUID,
    about: tuple[LinkedItem, ...],
) -> None:
    """The one entry about this alert, on the clock of its pictures."""
    newest = evidence[-1]
    model = newest.model_version or "vision model"
    is_simulated = any(sample.simulated for sample in evidence)
    words = history_text.problem_found(
        kind,
        about[0],
        found_by="Sample AI, no real detection" if newest.sample_output else model,
        picture_count=len(evidence),
        simulated=is_simulated,
    )
    items = [history.with_own_words(ActorType.AI, item, words) for item in about]
    activity.record(
        session,
        ActivityEvent(
            actor=Actor(ActorType.AI, model),
            action="detection.finding_raised",
            target_type="attempt",
            target_id=attempt.attempt_id,
            target_label=attempt.label,
            sentence=words.sentence,
            detail=words.detail,
            items=(*items, LinkedItem("alert", incident_id, alert_title(kind, newest))),
            outcome=ActivityOutcome.SEEN,
            ai={
                "capability": "detection",
                "model": model,
                "sample": newest.sample_output,
                "references": [str(sample.id) for sample in evidence],
            },
            occurred_at=newest.frame_at or newest.sampled_at,
            sample=is_simulated,
            dedupe_key=f"detection:{attempt.attempt_id}:{kind}",
        ),
    )


# --- Settings -----------------------------------------------------------------------------------

_NAMES = {
    "is_on": "Watch my prints",
    "sensitivity": "Sensitivity",
    "persistence_s": "How long it must last",
    "keep_recent_s": "Keep recent pictures",
}
_SENSITIVITIES = {
    Sensitivity.LOW: "Low",
    Sensitivity.NORMAL: "Medium",
    Sensitivity.HIGH: "High",
}


def _shown(name: str, value: Any) -> str:
    if name == "is_on":
        return "on" if value else "off"

    if name == "sensitivity":
        return _SENSITIVITIES[Sensitivity(value)]

    if value % 3600 == 0:
        return f"{value // 3600} h"

    return f"{value // 60} min" if value % 60 == 0 else f"{value} s"


def _old_to_new(name: str, one: Mapping[str, Any]) -> str:
    return f"{_shown(name, one['from'])} to {_shown(name, one['to'])}."


def settings_lines(changes: Mapping[str, Mapping[str, Any]]) -> str:
    """Each one by its name: "Sensitivity Medium to High."."""
    return " ".join(f"{_NAMES[name]} {_old_to_new(name, one)}" for name, one in changes.items())


def settings_words(changes: Mapping[str, Mapping[str, Any]]) -> history_text.Words:
    if len(changes) > 1:
        return history_text.Words(
            sentence=t"Changed {len(changes)} settings", detail=settings_lines(changes)
        )

    ((name, one),) = changes.items()
    line = _old_to_new(name, one)
    detail = f"{line[:1].upper()}{line[1:]}"

    if name == "is_on":
        return history_text.Words(
            sentence=t'Turned "{_NAMES[name]}" {_shown(name, one["to"])}', detail=detail
        )

    return history_text.Words(sentence=t'Changed "{_NAMES[name]}"', detail=detail)


def value_names(changes: Mapping[str, Any], source: DetectionSource | None) -> list[str]:
    """The switch of the recording and that of an own printer are two values."""
    return [
        history.setting_value(
            f"detection.{source}.is_on" if name == "is_on" else f"detection.{name}"
        )
        for name in changes
    ]


def settings_changed(
    session: Session,
    actor: Actor,
    changes: dict[str, Any],
    *,
    source: DetectionSource | None = None,
    pictures_go: bool = False,
) -> None:
    """``pictures_go``: a shorter time takes pictures away, and no undo brings those back."""
    words = settings_words(changes)
    values = value_names(changes, source)
    rule = history.while_unchanged(values)

    if pictures_go:
        rule = UndoRule(possible=False, reason=PICTURES_DELETED)

    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=SETTINGS_CHANGED,
            target_type="ai_detection",
            target_id=None,
            sentence=words.sentence,
            detail=words.detail,
            changes=changes,
            facts={"source": source},
            undo=rule,
            ends_undo=history.changed(values),
        ),
    )


# --- Pictures of the next print -----------------------------------------------------------------


def _size(max_bytes: int) -> str:
    if max_bytes % 1_000_000_000 == 0:
        return f"{max_bytes // 1_000_000_000} GB"

    return f"{max_bytes / 1_000_000:g} MB"


def saving_switched(
    session: Session,
    actor: Actor,
    *,
    turned_on: bool,
    saved_print_id: UUID,
    max_bytes: int,
    last_day: date,
    can_undo: bool,
) -> None:
    now = "on" if turned_on else "off"
    values = [SAVE_NEXT_PRINT]
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=SAVING_TURNED_ON if turned_on else SAVING_TURNED_OFF,
            target_type="ai_saved_print",
            target_id=saved_print_id,
            sentence=t"Turned saving pictures of the next print {now}",
            detail=f"At most {_size(max_bytes)}, until {last_day.day} {last_day:%B %Y}.",
            changes={"saving": change(not turned_on, turned_on)},
            undo=history.while_unchanged(values)
            if can_undo
            else UndoRule(possible=False, reason="not_offered"),
            ends_undo=history.changed(values),
        ),
    )


def saved_pictures_deleted(
    session: Session,
    actor: Actor,
    *,
    saved_print_id: UUID,
    print_item: LinkedItem | None,
    count: int,
) -> None:
    """A print that the printer gave no name can only be left out."""
    has_name = print_item is not None and print_item.name is not None
    pictures = "the saved pictures"
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=SAVED_PICTURES_DELETED,
            target_type="ai_saved_print",
            target_id=saved_print_id,
            sentence=t"Deleted {pictures} of {print_item}" if has_name else t"Deleted {pictures}",
            detail=f"{counted(count, 'picture')}.",
            items=() if print_item is None else (print_item,),
            undo=UndoRule(possible=False, reason=PICTURES_DELETED),
        ),
    )
