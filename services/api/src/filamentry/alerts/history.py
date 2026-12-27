"""How this module's history entries are written: what they link to, when, and their undo.

The words are in ``history_text.py``. What happened at the printer stands at its own time and is a
sample when it came from the demo; what the owner does with an alert is always his own.
"""

from collections.abc import Mapping, Sequence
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
from filamentry.alerts import history_text, unwatched
from filamentry.alerts.contracts import PRINT_END_CATEGORIES, AlertCategory, AlertSignal
from filamentry.alerts.history_text import Words
from filamentry.alerts.models import Incident, Period
from filamentry.alerts.owner_state import OwnerState, state_of, stored
from filamentry.core.errors import ConflictError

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


PICTURE_KEEPING_VALUE = "alerts.picture_keeping"

# Kept on an entry that can't be undone because it deleted pictures.
PICTURES_DELETED = "pictures_deleted"
# Of an undo that is refused: the shorter time that comes back would delete pictures at once.
PICTURES_WOULD_GO = "pictures_would_go"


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
        words = history_text.contact_lost(category, at, printer_answered=signal.printer_answered)
    elif category is AlertCategory.VISUAL_FAILURE and signal.simulated:
        words = history_text.problem_on_recording(signal.problem, named_print(incident))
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
        history_text.contact_back(
            category,
            lost_at=period.started_at,
            back_at=period.ended_at,
            not_watched=unwatched.within(incident, period),
        ),
        at=period.ended_at,
        dedupe_key=f"alert.closed:{period.id}",
    )


# --- What the owner did -------------------------------------------------------------------------


def _undo_facts(
    incidents: Sequence[Incident], before: Mapping[UUID, OwnerState]
) -> dict[str, dict[str, Any]]:
    """What undoing the entry needs: every alert as it was, and as the entry leaves it."""
    return {
        "alerts": {
            str(incident.id): {
                "before": stored(before[incident.id]),
                "after": stored(state_of(incident)),
            }
            for incident in incidents
        }
    }


def _record_done(
    session: Session,
    actor: Actor,
    incident: Incident,
    action: str,
    words: Words,
    *,
    before: OwnerState,
    changes: dict[str, Any],
    undo: UndoRule = NO_UNDO,
    changed_values: Sequence[str] = (),
    undoes_event_id: UUID | None = None,
) -> UUID:
    items = [_with_own_words("You", item, words) for item in about(incident)]

    return activity.record(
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
            facts=_undo_facts([incident], {incident.id: before}),
            undo=undo,
            ends_undo=dict.fromkeys(changed_values, CHANGED_SINCE),
            undoes_event_id=undoes_event_id,
        ),
    )


def seen_changed(
    session: Session, actor: Actor, incident: Incident, before: OwnerState, *, seen: bool
) -> UUID:
    alert = alert_item(incident)
    value = seen_value(incident.id)

    return _record_done(
        session,
        actor,
        incident,
        "alert.seen" if seen else "alert.marked_new",
        history_text.marked_as_seen([alert]) if seen else history_text.marked_as_new([alert]),
        before=before,
        changes={"seen": {"from": not seen, "to": seen}},
        undo=UndoRule(possible=True, depends_on=(value,)),
        changed_values=[value],
    )


def all_seen(
    session: Session,
    actor: Actor,
    incidents: Sequence[Incident],
    before: Mapping[UUID, OwnerState],
) -> UUID:
    """One entry for all of them, found from each alert and from what each is about."""
    return _record_marks(session, actor, incidents, before, "alerts.all_seen", seen=True)


def all_new(
    session: Session,
    actor: Actor,
    incidents: Sequence[Incident],
    before: Mapping[UUID, OwnerState],
) -> UUID:
    return _record_marks(session, actor, incidents, before, "alerts.marked_new", seen=False)


def _record_marks(
    session: Session,
    actor: Actor,
    incidents: Sequence[Incident],
    before: Mapping[UUID, OwnerState],
    action: str,
    *,
    seen: bool,
) -> UUID:
    alerts = [alert_item(incident) for incident in incidents]
    words = history_text.marked_as_seen(alerts) if seen else history_text.marked_as_new(alerts)
    values = [seen_value(incident.id) for incident in incidents]

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="alert",
            target_id=None,
            sentence=words.sentence,
            detail=words.detail,
            items=(*alerts, *_subjects_with_own_words(incidents, seen=seen)),
            changes={"seen": {"from": not seen, "to": seen}},
            facts=_undo_facts(incidents, before),
            undo=UndoRule(possible=True, depends_on=tuple(values)),
            ends_undo=dict.fromkeys(values, CHANGED_SINCE),
        ),
    )


def _subjects(incidents: Sequence[Incident]) -> list[LinkedItem]:
    """Each print, model and spool once, by its name when one of the alerts has it."""
    subjects: dict[UUID, LinkedItem] = {}

    for incident in incidents:
        for item in about(incident):
            known = subjects.get(item.id)
            subjects[item.id] = known if known is not None and known.name else item

    return list(subjects.values())


def _subjects_with_own_words(incidents: Sequence[Incident], *, seen: bool) -> list[LinkedItem]:
    """Each one names only the alerts that are about it."""
    alerts_about: dict[UUID, list[LinkedItem]] = {}

    for incident in incidents:
        for item in about(incident):
            alerts_about.setdefault(item.id, []).append(alert_item(incident))

    def words_about(item: LinkedItem) -> Words:
        named = alerts_about[item.id]

        return history_text.marked_as_seen(named) if seen else history_text.marked_as_new(named)

    return [_with_own_words("You", item, words_about(item)) for item in _subjects(incidents)]


def answer_changed(session: Session, actor: Actor, incident: Incident, before: OwnerState) -> None:
    old, new = before.answer, incident.answer
    seen_changed = before.is_new != (incident.handled_at is None)
    changes = {"answer": {"from": old, "to": new}}
    given = None

    # Taking back the only answer undoes the entry in which it was given.
    if new is None and old is not None:
        given = _entry_of_first_answer(session, incident)

    if given is not None:
        change = history_text.answer_line(old, new)
        undone = activity.undo_text(session, given.id, change=change)
        words = Words(sentence=undone.sentence, detail=undone.detail)
        _record_done(
            session,
            actor,
            incident,
            "alert.answered",
            words,
            before=before,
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
        before=before,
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


def pictures_deleted(session: Session, actor: Actor, incident: Incident, *, count: int) -> None:
    words = history_text.pictures_deleted(
        alert_item(incident), count, is_answered=incident.answer is not None
    )
    _record_done(
        session,
        actor,
        incident,
        "alert.pictures_deleted",
        words,
        before=state_of(incident),
        changes={},
        undo=UndoRule(possible=False, reason=PICTURES_DELETED),
    )


def picture_keeping_changed(
    session: Session, actor: Actor, *, before: int | None, after: int | None, deleted: int
) -> None:
    words = history_text.picture_keeping_changed(before, after)
    can_come_back = UndoRule(possible=True, depends_on=(PICTURE_KEEPING_VALUE,))
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="alerts.picture_keeping_changed",
            target_type="alert_settings",
            target_id=None,
            sentence=words.sentence,
            detail=words.detail,
            changes={"keep_pictures_s": {"from": before, "to": after}},
            facts={"pictures_deleted": deleted},
            undo=can_come_back
            if deleted == 0
            else UndoRule(possible=False, reason=PICTURES_DELETED),
            ends_undo={PICTURE_KEEPING_VALUE: CHANGED_SINCE},
        ),
    )


def picture_keeping_undone(session: Session, actor: Actor, entry: ActivityEntry) -> UUID:
    changes = taken_back(entry)
    change = history_text.keeping_line(
        changes["keep_pictures_s"]["from"], changes["keep_pictures_s"]["to"]
    )
    text = activity.undo_text(session, entry.id, change=change)

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="alerts.picture_keeping_undone",
            target_type="alert_settings",
            target_id=None,
            sentence=text.sentence,
            detail=text.detail,
            changes=changes,
            undoes_event_id=entry.id,
        ),
    )


# --- Undoing it from the history ----------------------------------------------------------------


def cannot_be_undone(reason: str, **facts: Any) -> ConflictError:
    """The same answer as that of the history, which only knows about recorded changes.

    ``facts`` are what the page needs besides, as JSON values.
    """
    return ConflictError(
        "This can't be undone any more.",
        code="cannot_be_undone",
        context={"reason": reason, "by_event_id": None, **facts},
    )


def taken_back(entry: ActivityEntry) -> dict[str, Any]:
    """The changes of an entry the other way round."""
    return {
        name: {"from": values["to"], "to": values["from"]} for name, values in entry.changes.items()
    }


def record_undone(
    session: Session,
    actor: Actor,
    entry: ActivityEntry,
    incidents: Sequence[Incident],
    before: Mapping[UUID, OwnerState],
) -> UUID:
    """About undoing ``entry``, or putting it back. The alerts are changed already."""
    changes = taken_back(entry)
    answer = changes.get("answer")
    text = activity.undo_text(
        session,
        entry.id,
        change=None if answer is None else history_text.answer_line(answer["from"], answer["to"]),
    )
    words = Words(sentence=text.sentence, detail=text.detail)

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="alert.undone",
            target_type=entry.target_type,
            target_id=entry.target_id,
            target_label=entry.target_label,
            sentence=words.sentence,
            detail=words.detail,
            items=(
                *(alert_item(incident) for incident in incidents),
                *(_with_own_words("You", item, words) for item in _subjects(incidents)),
            ),
            changes=changes,
            facts=_undo_facts(incidents, before),
            undoes_event_id=entry.id,
        ),
    )
