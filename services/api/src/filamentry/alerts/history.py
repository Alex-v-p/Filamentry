"""How this module's history entries are written: what they link to, when, and their undo.

The words are in ``history_text.py``. What happened at the printer stands at its own time and is a
sample when it came from the demo; what the owner does with an alert is always his own.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    APP,
    CHANGED_SINCE,
    NO_UNDO,
    ActivityEntry,
    ActivityEvent,
    ActivityFilter,
    ActivityOutcome,
    Actor,
    ActorType,
    LinkedItem,
    Sentence,
    TextPart,
    UndoAvailability,
    UndoRule,
    Wording,
)
from filamentry.activity.sentences import SENTENCE_LIMIT, write
from filamentry.alerts import history_text
from filamentry.alerts.contracts import PRINT_END_CATEGORIES, AlertCategory, AlertSignal
from filamentry.alerts.history_text import Words
from filamentry.alerts.models import Incident, Period

PRINTER = Actor(ActorType.CONNECTOR, "printer")
PRINT = "attempt"

# What the printer reported; Filamentry noticed the rest.
_REPORTED_BY_PRINTER = frozenset(
    {
        AlertCategory.NEEDS_ATTENTION,
        AlertCategory.TEMPERATURE,
        AlertCategory.FINISH_SHIFTED,
        # Only findings that arrive ready-made get here; AI writes its own entry.
        AlertCategory.VISUAL_FAILURE,
    }
)

# --- The values that entries change, and that an undo needs unchanged ---------------------------


def seen_value(incident_id: UUID) -> str:
    return f"alert.seen:{incident_id}"


def answer_value(incident_id: UUID) -> str:
    return f"alert.answer:{incident_id}"


def muted_value(kind: str) -> str:
    return f"alert_kind.muted:{kind}"


# --- What an entry links to ---------------------------------------------------------------------


def alert_item(incident: Incident) -> LinkedItem:
    return LinkedItem("alert", incident.id, incident.title)


def stored_item(item: LinkedItem) -> dict[str, Any]:
    """As ``Incident.about`` keeps it."""
    return {"kind": item.kind, "id": str(item.id), "name": item.name, "code": item.code}


def about(incident: Incident) -> list[LinkedItem]:
    """The print, its models and the spool, by the names the alert was reported with."""
    items = [
        LinkedItem(item["kind"], UUID(item["id"]), item["name"], item["code"])
        for item in incident.about
    ]

    # Whoever reported it did not say what the print is called.
    if incident.attempt_id is not None and all(item.id != incident.attempt_id for item in items):
        items.append(LinkedItem(PRINT, incident.attempt_id, None))

    return items


def named_print(incident: Incident) -> LinkedItem | None:
    """The print as a sentence can mention it."""
    return next((item for item in about(incident) if item.kind == PRINT and item.name), None)


def _own_sentence(who: str, sentence: Wording) -> Sentence:
    """For the history of the item itself: "You marked the alert Print finished as seen"."""
    first, *others = write(sentence, SENTENCE_LIMIT).parts
    assert isinstance(first, TextPart)  # noqa: S101 - these all start with their verb
    verb = f"{first.text[:1].lower()}{first.text[1:]}"

    return Sentence((TextPart(f"{who} {verb}"), *others))


def _with_own_words(who: str, item: LinkedItem, words: Words) -> LinkedItem:
    sentence = _own_sentence(who, words.in_item or words.sentence)

    return replace(item, sentence=sentence, detail=words.detail)


# --- What happened at the printer ---------------------------------------------------------------


def _record_seen(
    session: Session,
    incident: Incident,
    action: str,
    words: Words,
    *,
    at: datetime,
    dedupe_key: str,
    ends_undo: dict[str, str] | None = None,
) -> None:
    is_reported = incident.category in _REPORTED_BY_PRINTER
    items = about(incident)

    if words.in_item is not None:
        items = [_with_own_words("The printer", item, words) for item in items]

    activity.record(
        session,
        ActivityEvent(
            actor=PRINTER if is_reported else APP,
            action=action,
            target_type="alert",
            target_id=incident.id,
            target_label=incident.title,
            sentence=words.sentence,
            detail=words.detail,
            items=(alert_item(incident), *items),
            facts={"category": incident.category},
            # Whether it waits for the owner follows from the alert, so that is not stored.
            outcome=ActivityOutcome.SEEN,
            occurred_at=at,
            sample=incident.simulated,
            ends_undo=ends_undo or {},
            dedupe_key=dedupe_key,
        ),
    )


def alert_opened(session: Session, incident: Incident, signal: AlertSignal) -> None:
    if signal.has_own_entry or _is_end_of_print(signal):
        return

    category = AlertCategory(signal.category)
    at = signal.observed_at

    if history_text.is_outage(category):
        # An outage stands at the time it began, not when the limit had passed.
        at = incident.started_at
        words = history_text.contact_lost(category, at)
    elif category is AlertCategory.VISUAL_FAILURE and signal.simulated:
        words = history_text.problem_on_recording(named_print(incident))
    else:
        words = history_text.alert_opened(alert_item(incident), incident.detail)

    _record_seen(
        session,
        incident,
        "alert.opened",
        words,
        at=at,
        dedupe_key=f"alert.opened:{incident.id}",
    )


def _is_end_of_print(signal: AlertSignal) -> bool:
    """The printer module writes down how a print ended: one entry, not a second for its alert."""
    return signal.category in PRINT_END_CATEGORIES and signal.attempt_id is not None


def alert_is_back(
    session: Session, incident: Incident, signal: AlertSignal, *, period_count: int
) -> None:
    """The same problem again, on the same alert."""
    category = AlertCategory(signal.category)
    at = signal.observed_at

    if history_text.is_outage(category):
        at = incident.started_at
        words = history_text.contact_lost_again(
            category, since=at, times=period_count, first_at=incident.first_observed_at
        )
    else:
        words = history_text.alert_opened(alert_item(incident), incident.detail)

    _record_seen(
        session,
        incident,
        "alert.reopened",
        words,
        at=at,
        dedupe_key=f"alert.reopened:{signal.finding_key}",
        # It counts as new again, whatever the owner had made of the dot.
        ends_undo={seen_value(incident.id): CHANGED_SINCE},
    )


def contact_is_back(session: Session, incident: Incident, period: Period) -> None:
    """Only for an outage. That another problem ended shows on its alert."""
    category = AlertCategory(incident.category)

    if not history_text.is_outage(category) or period.ended_at is None:
        return

    _record_seen(
        session,
        incident,
        "alert.closed",
        history_text.contact_back(category, lost_at=period.started_at, back_at=period.ended_at),
        at=period.ended_at,
        dedupe_key=f"alert.closed:{period.id}",
    )


# --- What the owner did -------------------------------------------------------------------------


def _record_done(
    session: Session,
    actor: Actor,
    incident: Incident,
    action: str,
    words: Words,
    *,
    changes: dict[str, Any],
    undo: UndoRule = NO_UNDO,
    changed_values: Sequence[str] = (),
    undoes_event_id: UUID | None = None,
) -> None:
    items = [_with_own_words("You", item, words) for item in about(incident)]
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="alert",
            target_id=incident.id,
            target_label=incident.title,
            sentence=words.sentence,
            detail=words.detail,
            items=(alert_item(incident), *items),
            changes=changes,
            undo=undo,
            ends_undo=dict.fromkeys(changed_values, CHANGED_SINCE),
            undoes_event_id=undoes_event_id,
        ),
    )


def seen_changed(session: Session, actor: Actor, incident: Incident, *, seen: bool) -> None:
    alert = alert_item(incident)
    value = seen_value(incident.id)
    _record_done(
        session,
        actor,
        incident,
        "alert.seen" if seen else "alert.marked_new",
        history_text.marked_as_seen([alert]) if seen else history_text.marked_as_new(alert),
        changes={"seen": {"from": not seen, "to": seen}},
        undo=UndoRule(possible=True, depends_on=(value,)),
        changed_values=[value],
    )


def closed_by_owner(session: Session, actor: Actor, incident: Incident, *, was_new: bool) -> None:
    """Closing also marks a new alert as seen, and that is what this says. It can't be reopened.

    D9 has no words for closing itself. So for an alert that was seen before there is no entry: the
    alert keeps when it was closed and by whom.
    """
    if not was_new:
        return

    _record_done(
        session,
        actor,
        incident,
        "alert.resolved",
        history_text.marked_as_seen([alert_item(incident)]),
        changes={
            "open": {"from": True, "to": False},
            "seen": {"from": False, "to": True},
        },
        changed_values=[seen_value(incident.id)],
    )


def all_seen(session: Session, actor: Actor, incidents: Sequence[Incident]) -> None:
    """One entry for all of them, found from each alert and from what each is about."""
    alerts = [alert_item(incident) for incident in incidents]
    words = history_text.marked_as_seen(alerts)
    values = [seen_value(incident.id) for incident in incidents]
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="alerts.all_seen",
            target_type="alert",
            target_id=None,
            sentence=words.sentence,
            detail=words.detail,
            items=(*alerts, *_subjects_with_own_words(incidents)),
            changes={"seen": {"from": False, "to": True}},
            undo=UndoRule(possible=True, depends_on=tuple(values)),
            ends_undo=dict.fromkeys(values, CHANGED_SINCE),
        ),
    )


def _subjects_with_own_words(incidents: Sequence[Incident]) -> list[LinkedItem]:
    """Each print, model and spool once, naming only the alerts that are about it."""
    subjects: dict[UUID, LinkedItem] = {}
    alerts_about: dict[UUID, list[LinkedItem]] = {}

    for incident in incidents:
        for item in about(incident):
            known = subjects.get(item.id)
            subjects[item.id] = known if known is not None and known.name else item
            alerts_about.setdefault(item.id, []).append(alert_item(incident))

    return [
        _with_own_words("You", item, history_text.marked_as_seen(alerts_about[item.id]))
        for item in subjects.values()
    ]


def answer_changed(
    session: Session,
    actor: Actor,
    incident: Incident,
    *,
    old: str | None,
    new: str | None,
    seen_changed: bool,
) -> None:
    changes = {"answer": {"from": old, "to": new}}
    given = None

    # Taking back the only answer undoes the entry in which it was given.
    if new is None and old is not None:
        given = _entry_of_first_answer(session, incident)

    if given is not None and old is not None:
        change = history_text.answer_taken_back(old)
        undone = activity.undo_text(session, given.id, change=change)
        words = Words(sentence=undone.sentence, detail=undone.detail)
        _record_done(
            session,
            actor,
            incident,
            "alert.answered",
            words,
            changes=changes,
            undoes_event_id=given.id,
        )

        return

    words = history_text.answered(alert_item(incident), named_print(incident), old=old, new=new)
    value = answer_value(incident.id)
    _record_done(
        session,
        actor,
        incident,
        "alert.answered",
        words,
        changes=changes,
        undo=UndoRule(possible=True, depends_on=(value,)),
        changed_values=[value, *([seen_value(incident.id)] if seen_changed else [])],
    )


def _entry_of_first_answer(session: Session, incident: Incident) -> ActivityEntry | None:
    """The entry of the present answer, when there was none before it."""
    wanted = ActivityFilter(item_ids=(incident.id,), actions=("alert.answered",))
    entries, _ = activity.list_events(session, wanted, limit=1)
    given = entries[0] if entries else None

    if given is None or given.changes["answer"]["from"] is not None:
        return None

    return given if given.undo.availability is UndoAvailability.POSSIBLE else None
