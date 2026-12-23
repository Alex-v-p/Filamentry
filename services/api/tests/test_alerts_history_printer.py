"""What the history says about alerts that open, come back and end by themselves."""

from dataclasses import replace
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    OWNER,
    ActivityEntry,
    ActivityFilter,
    ActivityOutcome,
    ActorType,
    LinkedItem,
)
from filamentry.alerts import history_text
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal
from filamentry.alerts.history_text import Words
from filamentry.alerts.models import Incident
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_alerts_support import at, close_by_owner, signal

pytestmark = pytest.mark.postgres

CAMERA = AlertCategory.CAMERA_INTERRUPTED
STATUS = AlertCategory.TELEMETRY_INTERRUPTED


def _outage(category: AlertCategory, since: float, reported: float) -> AlertSignal:
    """Reported once the limit passed, but it began with the last good reading."""
    return replace(signal(category, reported, key="stream:a"), started_at=at(since))


def _entries(session: Session) -> list[ActivityEntry]:
    """Oldest first."""
    entries, _ = activity.list_events(session, ActivityFilter(), limit=100)

    return entries[::-1]


def test_lost_and_back_are_two_entries_at_the_time_each_began(session: Session) -> None:
    for _ in range(2):
        alerts.report(session, _outage(CAMERA, 0, 2))

    for _ in range(2):
        alerts.resolve(session, "stream:a", at(11), recovered_at=at(10))

    lost, back = _entries(session)
    # The recording's 17:00 UTC is 18:00 in the time zone of the app.
    check_entry(lost, reads="Camera picture lost", under="No new picture since 18:00.")
    check_entry(
        back,
        reads="Camera picture is back",
        under="There was none for 10 minutes, from 18:00 to 18:10.",
    )
    assert (lost.occurred_at, back.occurred_at) == (at(0), at(10))
    assert {entry.actor_type for entry in (lost, back)} == {ActorType.APP}
    assert {entry.outcome for entry in (lost, back)} == {ActivityOutcome.SEEN}
    assert all(entry.sample and entry.target_id for entry in (lost, back))


def test_lost_again_names_the_alert_it_belongs_to(session: Session) -> None:
    alerts.report(session, _outage(STATUS, 0, 3))
    # Back for a moment, but not long enough to close.
    alerts.recovering(session, "stream:a", at(5))
    alerts.report(session, _outage(STATUS, 6, 9))
    alerts.resolve(session, "stream:a", at(12), recovered_at=at(11))
    alerts.report(session, _outage(STATUS, 13, 16))

    lost, again, back, third = _entries(session)
    assert written_out(lost.sentence) == "Printer status lost"
    check_entry(
        again,
        reads="Printer status lost again",
        under="Lost twice, now since 18:06. Same alert as at 18:00.",
    )
    assert written_out(back.detail) == "There was none for 5 minutes, from 18:06 to 18:11."
    assert written_out(third.detail).startswith("Lost three times, now since 18:13.")
    assert len({entry.target_id for entry in (lost, again, back, third)}) == 1


def test_contact_that_returns_after_the_owner_closed_its_alert_is_still_written_down(
    session: Session,
) -> None:
    reported = alerts.report(session, _outage(CAMERA, 0, 2))
    close_by_owner(session, reported.incident_id)

    for minute in (11, 12):
        alerts.resolve(session, "stream:a", at(minute), recovered_at=at(10))

    assert the_entry(session, "alert.closed").occurred_at == at(10)


def test_an_outage_that_nobody_watched_any_more_never_reads_as_back(session: Session) -> None:
    alerts.report(session, _outage(CAMERA, 0, 2))
    alerts.stop_watching(session, "stream:a", at(5))

    assert [entry.action for entry in _entries(session)] == ["alert.opened"]


def test_another_alert_reads_as_its_title_and_text(session: Session) -> None:
    attempt_id, model_id, spool_id = uuid4(), uuid4(), uuid4()
    about = (
        LinkedItem("attempt", attempt_id, "Label"),
        LinkedItem("model", model_id, "Two-tone label"),
        LinkedItem("spool", spool_id, "White", "W-02"),
    )
    paused = signal(
        AlertCategory.NEEDS_ATTENTION, 0, attempt_id=attempt_id, title="Printer needs you"
    )
    reported = alerts.report(session, replace(paused, about=about, simulated=False))

    entry = the_entry(session, "alert.opened")
    check_entry(
        entry,
        reads="[Printer needs you]",
        under="Synthetic detail.",
        linked={reported.incident_id, attempt_id, model_id, spool_id},
    )
    assert (entry.actor_type, entry.sample) == (ActorType.CONNECTOR, False)
    assert entry.occurred_at == at(0)


def test_a_problem_the_recording_found_names_the_print(session: Session) -> None:
    attempt_id = uuid4()
    found = signal(AlertCategory.VISUAL_FAILURE, 0, attempt_id=attempt_id)
    alerts.report(session, replace(found, about=(LinkedItem("attempt", attempt_id, "Label"),)))
    # Seen again: the same alert, and no news.
    alerts.report(session, signal(AlertCategory.VISUAL_FAILURE, 1, attempt_id=attempt_id))

    entry = the_entry(session, "alert.opened")
    under = (
        "Found by: Demo recording, in one simulated picture. "
        "The print result and your filament are unchanged."
    )
    check_entry(
        entry,
        reads="Found a possible problem on [Label]",
        under=under,
        linked={attempt_id},
        own={attempt_id: ("The printer found a possible problem", under)},
    )


@pytest.mark.parametrize(
    "category",
    [
        AlertCategory.PRINTER_FAILURE,
        AlertCategory.PRINT_FINISHED,
        AlertCategory.PRINT_ENDED_UNKNOWN,
        AlertCategory.PRINT_CANCELLED,
    ],
)
def test_the_end_of_a_print_and_its_result_are_left_to_the_printer_module(
    session: Session, category: AlertCategory
) -> None:
    attempt_id = uuid4()
    alerts.report(session, signal(category, 0, attempt_id=attempt_id))
    alerts.handle_print_result(session, OWNER, attempt_id)

    assert _entries(session) == []


def test_an_alert_with_an_entry_elsewhere_adds_none(session: Session) -> None:
    alerts.report(session, replace(signal(AlertCategory.VISUAL_FAILURE, 0), has_own_entry=True))

    assert _entries(session) == []


def _text(entry: ActivityEntry) -> tuple[object, ...]:
    return entry.sentence, entry.detail, entry.items


def test_stored_entries_keep_their_words(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    attempt_id: UUID = uuid4()
    first = alerts.report(
        session,
        replace(
            signal(AlertCategory.TEMPERATURE, 0, key="heat", title="Nozzle dropped"),
            about=(LinkedItem("attempt", attempt_id, "Label"),),
        ),
    )
    before = _text(the_entry(session, "alert.opened"))

    monkeypatch.setattr(
        history_text, "alert_opened", lambda alert, detail: Words(sentence=t"Other {alert}")
    )
    alerts.report(
        session,
        replace(
            signal(AlertCategory.TEMPERATURE, 1, key="heat", title="Nozzle dropped further"),
            about=(LinkedItem("attempt", attempt_id, "Renamed label"),),
        ),
    )

    assert session.get_one(Incident, first.incident_id).title == "Nozzle dropped further"
    assert _text(the_entry(session, "alert.opened")) == before
