"""Undoing entries of the alerts module from the history (``core/undo.py``).

Only what the owner decided comes back: a dot, an answer with the closing it brought, a muted kind.
Pictures that were deleted stay deleted, and nothing here reaches a printer.
"""

from collections.abc import Callable, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import CHANGED_SINCE, NOT_OFFERED, OWNER, ActivityEntry, Actor
from filamentry.alerts import grouping, history, history_text, inbox, mutes, pictures, service
from filamentry.alerts.models import Incident
from filamentry.alerts.owner_state import OwnerState, read, state_of
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry

type _Undo = Callable[[Session, Actor, UUID], UndoEffect]


def register(registry: UndoRegistry) -> None:
    registry.add(
        (
            "alert.answered",
            "alert.marked_new",
            "alert.seen",
            "alerts.all_seen",
            "alerts.marked_new",
        ),
        _handler(_undo_on_alerts, supports_entry=lambda entry: bool(entry.facts.get("alerts"))),
    )
    registry.add(("alerts.picture_keeping_changed",), _handler(_undo_picture_keeping))
    registry.add(
        ("alert_kind.muted", "alert_kind.unmuted"),
        _handler(mutes.undo, supports_entry=lambda entry: mutes.has_undo_facts(entry.facts)),
    )


def _handler(
    undo: _Undo, *, supports_entry: Callable[[ActivityEntry], bool] | None = None
) -> UndoHandler:
    def preview(session: Session, event_id: UUID) -> UndoEffect:
        """The undo itself, taken back, so it can't say something else than the undo."""
        savepoint = session.begin_nested()

        try:
            effect = undo(session, OWNER, event_id)
        finally:
            savepoint.rollback()

        return UndoEffect(None, effect.changes, effect.facts)

    return UndoHandler(preview=preview, undo=undo, supports_entry=supports_entry)


def _undo_on_alerts(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    """All alerts of the entry, or none when one of them changed since."""
    alerts = activity.get_event(session, event_id).facts.get("alerts")

    # An entry from before these facts were kept.
    if not alerts:
        raise history.cannot_be_undone(NOT_OFFERED)

    incidents = _locked(session, [UUID(alert_id) for alert_id in alerts])
    entry = activity.require_undoable(session, event_id)
    before = {incident.id: state_of(incident) for incident in incidents}

    for incident in incidents:
        kept = alerts[str(incident.id)]
        left, earlier = read(kept["after"]), read(kept["before"])

        if "answer" in entry.changes:
            _put_back_answer(session, incident, left, earlier)
        else:
            _put_back_dot(incident, left, earlier)

    session.flush()
    undone_id = history.record_undone(session, actor, entry, incidents, before)

    changes = history.taken_back(entry)

    return UndoEffect(undone_id, changes, facts={"detail": history_text.undo_line(changes)})


def _undo_picture_keeping(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    """Only the choice comes back. An entry whose choice deleted pictures has no undo, and one whose
    undo would delete some is refused."""
    entry = activity.require_undoable(session, event_id)
    kept = entry.changes["keep_pictures_s"]

    pictures.put_keeping_back(session, left=kept["to"], earlier=kept["from"])
    undone_id = history.picture_keeping_undone(session, actor, entry)
    line = history_text.keeping_line(kept["to"], kept["from"])

    return UndoEffect(undone_id, history.taken_back(entry), facts={"detail": line})


def _locked(session: Session, alert_ids: Sequence[UUID]) -> Sequence[Incident]:
    """The alerts as they are now, locked as marking one or all of them as seen does."""
    if len(alert_ids) == 1:
        return [inbox.lock_incident(session, alert_ids[0])]

    service.lock_all_incidents(session)

    return session.scalars(
        select(Incident)
        .where(Incident.id.in_(alert_ids))
        .order_by(Incident.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()


def _put_back_dot(incident: Incident, left: OwnerState, earlier: OwnerState) -> None:
    now = state_of(incident)

    # Noting how the print went handles its alert for good, and adds no entry about the alert.
    noted_at = incident.result_noted_at
    is_noted_since = noted_at and left.handled_at and noted_at > left.handled_at

    if is_noted_since or (now.new_since, now.is_new) != (left.new_since, left.is_new):
        raise history.cannot_be_undone(CHANGED_SINCE)

    incident.handled_at = earlier.handled_at
    # The answer may have been taken back since.
    incident.handled_by_answer = earlier.handled_by_answer and incident.answer is not None


def _put_back_answer(
    session: Session, incident: Incident, left: OwnerState, earlier: OwnerState
) -> None:
    """The dot and the closing follow only while they are as the answer left them.

    Something else can have changed them since: the owner marked it as new, or the problem ended.
    """
    now = state_of(incident)

    if now.answer != left.answer:
        raise history.cannot_be_undone(CHANGED_SINCE)

    incident.answer = earlier.answer

    if now.dot == left.dot:
        incident.handled_at = earlier.handled_at
        incident.handled_by_answer = earlier.handled_by_answer
    elif earlier.answer is None:
        incident.handled_by_answer = False

    if now.closing == left.closing:
        _put_back_closing(session, incident, earlier)


def _put_back_closing(session: Session, incident: Incident, earlier: OwnerState) -> None:
    if earlier.resolved_at is None:
        latest = grouping.latest_incident(session, incident.incident_key)

        # A newer alert took over, and only one about the same problem can be open.
        if latest is None or latest.id != incident.id:
            return

        incident.resolved_at = None
    else:
        # It can have been seen again since, and never closes before that.
        incident.resolved_at = max(earlier.resolved_at, incident.last_observed_at)

    incident.closed_by = earlier.closed_by
