"""What the history says about what the owner does with alerts, and what can be undone."""

from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    OWNER,
    ActivityEntry,
    ActivityEvent,
    ActivityFilter,
    ActivityResult,
    ActivityTopic,
    LinkedItem,
    UndoAvailability,
)
from filamentry.alerts import inbox, mutes
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertKind
from filamentry.core.clock import local_timezone, utc_now
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_alerts_support import at, signal

pytestmark = pytest.mark.postgres


def _entries(session: Session, *item_ids: UUID) -> list[ActivityEntry]:
    """Newest first."""
    entries, _ = activity.list_events(session, ActivityFilter(item_ids=item_ids), limit=100)

    return entries


def _strands(session: Session, print_id: UUID, *, name: str | None = "Label") -> UUID:
    found = signal(
        AlertCategory.VISUAL_FAILURE, 0, attempt_id=print_id, title="Possible loose strands"
    )
    about = (LinkedItem("attempt", print_id, name),)

    return alerts.report(session, replace(found, about=about)).incident_id


def _mark(session: Session, incident_id: UUID, *, seen: bool) -> None:
    inbox.set_seen(session, OWNER, incident_id, seen=seen, shown_new_since=utc_now())


# --- Answers ------------------------------------------------------------------------------------


def test_an_answer_and_another_one_are_one_entry_each(session: Session) -> None:
    print_id = uuid4()
    alert_id = _strands(session, print_id)

    for value in (inbox.DISMISSED, inbox.DISMISSED, inbox.CONFIRMED, inbox.CONFIRMED):
        inbox.answer(session, OWNER, alert_id, value=value)

    changed, answered, _ = _entries(session, alert_id)
    check_entry(
        answered,
        reads="Answered the alert [Possible loose strands] of [Label]",
        under="Looks fine.",
        linked={alert_id, print_id},
        own={print_id: ("You answered the alert [Possible loose strands]", "Looks fine.")},
    )
    under = "Looks fine to I saw it too."
    check_entry(
        changed,
        reads="Changed the answer to the alert [Possible loose strands] of [Label]",
        under=under,
        linked={alert_id, print_id},
        own={print_id: ("You changed the answer to the alert [Possible loose strands]", under)},
    )
    # His own judgement, also of an alert from the demo.
    assert not answered.sample and not changed.sample
    assert answered.undo.by_event_id == changed.id
    assert changed.undo.availability is UndoAvailability.POSSIBLE


def test_taking_back_the_only_answer_undoes_its_entry(session: Session) -> None:
    alert_id = _strands(session, uuid4(), name=None)

    for value in (inbox.DISMISSED, None, None, inbox.CONFIRMED):
        inbox.answer(session, OWNER, alert_id, value=value)

    again, undone, answered, _ = _entries(session, alert_id)
    assert undone.undoes_event_id == answered.id
    assert answered.result is ActivityResult.UNDONE
    assert written_out(undone.sentence) == "Undid: Answered the alert [Possible loose strands]"
    assert written_out(undone.detail).startswith("Looks fine to not answered. Undoes the entry")
    assert written_out(again.sentence) == "Answered the alert [Possible loose strands]"


def test_taking_back_a_changed_answer_is_another_change(session: Session) -> None:
    alert_id = _strands(session, uuid4())

    for value in (inbox.DISMISSED, inbox.CONFIRMED, None):
        inbox.answer(session, OWNER, alert_id, value=value)

    newest = _entries(session, alert_id)[0]
    assert newest.undoes_event_id is None
    assert written_out(newest.detail) == "I saw it too to not answered."


# --- Seen and new -------------------------------------------------------------------------------


def test_marking_as_seen_and_as_new_end_each_others_undo(session: Session) -> None:
    print_id = uuid4()
    alert_id = _strands(session, print_id)

    for seen in (True, True, False, False):
        _mark(session, alert_id, seen=seen)

    new, seen_entry, _ = _entries(session, alert_id)
    check_entry(
        seen_entry,
        reads="Marked the alert [Possible loose strands] as seen",
        linked={print_id},
        own={print_id: ("You marked the alert [Possible loose strands] as seen", "")},
    )
    assert written_out(new.sentence) == "Marked the alert [Possible loose strands] as new"
    assert seen_entry.undo.by_event_id == new.id
    assert new.undo.availability is UndoAvailability.POSSIBLE


def test_an_alert_that_comes_back_ends_the_undo_of_marking_it_as_seen(session: Session) -> None:
    camera = AlertCategory.CAMERA_INTERRUPTED
    alert_id = alerts.report(session, signal(camera, 0, key="camera:a")).incident_id
    _mark(session, alert_id, seen=True)
    alerts.recovering(session, "camera:a", at(1))
    alerts.report(session, signal(camera, 3, key="camera:a"))

    seen = the_entry(session, "alert.seen")
    assert seen.undo.by_event_id == the_entry(session, "alert.reopened").id


def test_marking_all_as_seen_is_one_entry_found_from_every_alert(session: Session) -> None:
    label, clip = uuid4(), uuid4()
    strands = _strands(session, label)
    paused = alerts.report(
        session,
        signal(AlertCategory.NEEDS_ATTENTION, 1, attempt_id=label, title="Printer needs you"),
    ).incident_id
    ended = alerts.report(
        session,
        signal(AlertCategory.PRINT_FINISHED, 2, attempt_id=clip, title="Print finished"),
    ).incident_id

    for _ in range(2):
        inbox.mark_all_seen(session, OWNER, as_of=utc_now())

    entry = the_entry(session, "alerts.all_seen")
    assert written_out(entry.sentence) == "Marked 3 alerts as seen"
    assert {part.plain for part in entry.detail if part.type == "link"} == {
        "Possible loose strands",
        "Printer needs you",
        "Print finished",
    }
    own = {item.id: written_out(item.sentence) for item in entry.items if item.sentence}
    assert own == {
        label: "You marked 2 alerts as seen",
        clip: "You marked the alert [Print finished] as seen",
    }
    assert {strands, paused, ended} <= {item.id for item in entry.items}
    assert entry.undo.availability is UndoAvailability.POSSIBLE


def test_marking_all_with_one_new_alert_names_it(session: Session) -> None:
    _strands(session, uuid4())
    inbox.mark_all_seen(session, OWNER, as_of=utc_now())

    entry = the_entry(session, "alerts.all_seen")
    assert written_out(entry.sentence) == "Marked the alert [Possible loose strands] as seen"


def test_closing_an_alert_twice_is_one_entry_without_undo(session: Session) -> None:
    alert_id = _strands(session, uuid4())

    for _ in range(2):
        inbox.close(session, OWNER, alert_id)

    entry = the_entry(session, "alert.resolved")
    assert entry.changes == {
        "open": {"from": True, "to": False},
        "seen": {"from": False, "to": True},
    }
    assert entry.undo.reason == "not_offered"


def test_closing_an_alert_that_was_seen_does_not_say_so_again(session: Session) -> None:
    alert_id = _strands(session, uuid4())
    _mark(session, alert_id, seen=True)
    inbox.close(session, OWNER, alert_id)

    assert [entry.action for entry in _entries(session, alert_id)] == ["alert.seen", "alert.opened"]


# --- Changed without an entry -------------------------------------------------------------------


def _save_result(session: Session, print_id: UUID) -> None:
    """As the printer module does: its entry names what noting the result is about to change."""
    changed = alerts.values_changed_by_result(session, print_id)
    activity.record(
        session,
        ActivityEvent(
            actor=OWNER,
            action="test.result_saved",
            target_type="attempt",
            target_id=print_id,
            sentence="Synthetic result",
            ends_undo=dict.fromkeys(changed, CHANGED_SINCE),
        ),
    )
    alerts.handle_print_result(session, OWNER, print_id)


def test_the_result_of_a_print_ends_the_undo_of_marking_its_alert_as_new(session: Session) -> None:
    print_id = uuid4()
    finished = signal(AlertCategory.PRINT_FINISHED, 0, attempt_id=print_id)
    alert_id = alerts.report(session, finished).incident_id
    _mark(session, alert_id, seen=True)
    # It is seen already, so the result would change nothing.
    assert alerts.values_changed_by_result(session, print_id) == ()

    _mark(session, alert_id, seen=False)
    _save_result(session, print_id)

    marked_new = the_entry(session, "alert.marked_new")
    assert marked_new.undo.by_event_id == the_entry(session, "test.result_saved").id
    assert alerts.values_changed_by_result(session, print_id) == ()


def test_the_result_of_a_print_ends_the_undo_of_a_mute_that_waited_for_it(
    session: Session,
) -> None:
    print_id = uuid4()
    mutes.set_choice(
        session,
        OWNER,
        AlertKind.HOURS,
        muted=True,
        until=None,
        attempt_id=print_id,
        version=0,
    )
    _save_result(session, print_id)

    muted = the_entry(session, "alert_kind.muted")
    assert muted.undo.by_event_id == the_entry(session, "test.result_saved").id
    assert alerts.values_changed_by_result(session, print_id) == ()


# --- Muting -------------------------------------------------------------------------------------


def _set(session: Session, *, muted: bool, version: int, until: datetime | None = None) -> None:
    mutes.set_choice(
        session,
        OWNER,
        AlertKind.CAMERA,
        muted=muted,
        until=until,
        attempt_id=None,
        version=version,
    )


def test_muting_and_turning_on_again_are_one_entry_each(session: Session) -> None:
    tomorrow = utc_now().astimezone(local_timezone()) + timedelta(days=1)
    until = tomorrow.replace(hour=7, minute=0, second=0, microsecond=0)

    for _ in range(2):
        _set(session, muted=True, version=0, until=until)

    for _ in range(2):
        _set(session, muted=False, version=1)

    muted = the_entry(session, "alert_kind.muted")
    unmuted = the_entry(session, "alert_kind.unmuted")
    check_entry(muted, reads='Muted "Camera lost or back"', under="Until tomorrow 07:00.")
    check_entry(unmuted, reads='Turned "Camera lost or back" on again')
    assert muted.topic is ActivityTopic.ALERTS
    assert muted.undo.by_event_id == unmuted.id
    assert datetime.fromisoformat(unmuted.changes["muted_until"]["from"]) == until


def test_a_mute_that_waits_for_the_print_says_so(session: Session) -> None:
    mutes.set_choice(
        session,
        OWNER,
        AlertKind.HOURS,
        muted=True,
        until=None,
        attempt_id=uuid4(),
        version=0,
    )

    assert written_out(the_entry(session, "alert_kind.muted").detail) == "Until this print ends."
