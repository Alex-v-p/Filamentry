"""Undoing answers, dots and muted kinds from the history (D9, "Undo"; D7, "Muting")."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from filamentry.activity.contracts import CHANGED_SINCE
from filamentry.activity.sentences import moment
from filamentry.alerts import service as alerts
from filamentry.alerts import sources
from filamentry.alerts.contracts import AlertCategory, AlertSignal
from filamentry.alerts.models import Incident
from filamentry.core.clock import local_timezone, utc_now
from tests.test_activity_history_support import ACTIVITY, Factory, ask, entry
from tests.test_alerts_support import at, running_print, signal

pytestmark = pytest.mark.postgres

ALERTS = "/api/v1/alerts"

# What the owner can change on an alert.
OWNER_FIELDS = ("is_new", "new_since", "answer", "closed_by", "resolved_at", "state")


def _report(factory: Factory, *signals: AlertSignal) -> list[str]:
    with factory.begin() as session:
        return [str(alerts.report(session, one).incident_id) for one in signals]


def _strands(factory: Factory) -> str:
    found = signal(
        AlertCategory.VISUAL_FAILURE, 0, attempt_id=uuid4(), title="Possible loose strands"
    )

    return _report(factory, found)[0]


def _state(client: TestClient, alert_id: str) -> dict[str, Any]:
    alert = client.get(f"{ALERTS}/{alert_id}").json()

    return {name: alert[name] for name in OWNER_FIELDS}


def _newest(client: TestClient, *actions: str) -> str:
    return str(ask(client, action=list(actions))["items"][0]["id"])


def _answer(client: TestClient, alert_id: str, answer: str | None) -> str:
    done = client.post(f"{ALERTS}/{alert_id}/answer", json={"answer": answer})
    assert done.status_code == 200, done.text

    return _newest(client, "alert.answered")


def _mark(client: TestClient, alert_id: str, *, seen: bool) -> str:
    body = {"seen": seen, "new_since": _state(client, alert_id)["new_since"]}
    assert client.put(f"{ALERTS}/{alert_id}/seen", json=body).status_code == 200

    return _newest(client, "alert.seen" if seen else "alert.marked_new")


def _undo(client: TestClient, event_id: str, key: str | None = None) -> Any:
    headers = {"Idempotency-Key": key or str(uuid4())}

    return client.post(f"{ACTIVITY}/{event_id}/undo", headers=headers)


def _undone(client: TestClient, event_id: str) -> str:
    """The entry about undoing this one, which says what the preview said."""
    preview = ask(client, f"/{event_id}/undo")
    done = _undo(client, event_id)
    assert done.status_code == 200, done.text
    assert {name: done.json()[name] for name in preview} == preview

    return str(done.json()["event_id"])


def _refusal(client: TestClient, event_id: str) -> str:
    """The reason, which the preview gives too."""
    preview = client.get(f"{ACTIVITY}/{event_id}/undo")
    refused = _undo(client, event_id)
    assert (preview.status_code, refused.status_code) == (409, 409)
    assert preview.json()["context"] == refused.json()["context"]
    assert refused.json()["code"] == "cannot_be_undone"

    return str(refused.json()["context"]["reason"])


def _summary(client: TestClient, event_id: str) -> str:
    return str(entry(client, UUID(event_id))["summary"])


def _undoes(client: TestClient, event_id: str) -> str:
    occurred_at = datetime.fromisoformat(entry(client, UUID(event_id))["occurred_at"])

    return f"Undoes the entry of {moment(occurred_at)}."


# --- Answers --------------------------------------------------------------------------------------


def test_undoing_looks_fine_opens_the_alert_with_its_dot(
    client: TestClient, session_factory: Factory
) -> None:
    alert_id = _strands(session_factory)
    unanswered = _state(client, alert_id)
    answered = _answer(client, alert_id, "dismissed")
    closed = _state(client, alert_id)
    assert (closed["is_new"], closed["closed_by"]) == (False, "owner")

    undone = _undone(client, answered)

    assert _state(client, alert_id) == unanswered
    assert _summary(client, undone) == (
        "Undid: Answered the alert Possible loose strands\n"
        f"Looks fine to not answered. {_undoes(client, answered)}"
    )
    assert entry(client, UUID(answered))["undo"]["by_event_id"] == undone

    put_back = _undone(client, undone)

    # Also the time at which it was closed.
    assert _state(client, alert_id) == closed
    assert _summary(client, put_back) == (
        "Put back: Answered the alert Possible loose strands\n"
        f"Not answered to Looks fine. {_undoes(client, undone)}"
    )
    assert entry(client, UUID(answered))["undo"]["availability"] == "possible"


def test_undoing_a_changed_answer_gives_the_first_one_back(
    client: TestClient, session_factory: Factory
) -> None:
    alert_id = _strands(session_factory)
    first = _answer(client, alert_id, "dismissed")
    closed = _state(client, alert_id)
    changed = _answer(client, alert_id, "confirmed")
    assert _state(client, alert_id)["state"] == "open"

    # The first answer isn't the present one any more.
    assert _refusal(client, first) == CHANGED_SINCE

    undone = _undone(client, changed)

    assert _state(client, alert_id) == closed
    assert _summary(client, undone) == (
        "Undid: Changed the answer to the alert Possible loose strands\n"
        f"I saw it too to Looks fine. {_undoes(client, changed)}"
    )
    assert entry(client, UUID(first))["undo"]["availability"] == "possible"


def test_taking_an_answer_back_on_the_alert_can_be_put_back_in_the_history(
    client: TestClient, session_factory: Factory
) -> None:
    alert_id = _strands(session_factory)
    _answer(client, alert_id, "dismissed")
    closed = _state(client, alert_id)
    taken_back = _answer(client, alert_id, None)

    _undone(client, taken_back)

    assert _state(client, alert_id) == closed


def test_undoing_an_answer_leaves_what_happened_to_the_alert_since(
    client: TestClient, session_factory: Factory
) -> None:
    found = signal(AlertCategory.VISUAL_FAILURE, 0, attempt_id=uuid4())
    [alert_id] = _report(session_factory, found)
    answered = _answer(client, alert_id, "confirmed")

    with session_factory.begin() as session:
        alerts.resolve(session, found.incident_key, at(5))

    _undone(client, answered)

    now = _state(client, alert_id)
    assert (now["answer"], now["closed_by"], now["is_new"]) == (None, "problem", True)


def test_undoing_an_answer_leaves_a_dot_that_the_owner_put_back(
    client: TestClient, session_factory: Factory
) -> None:
    alert_id = _strands(session_factory)
    answered = _answer(client, alert_id, "confirmed")
    _mark(client, alert_id, seen=False)
    _mark(client, alert_id, seen=True)

    _undone(client, answered)

    now = _state(client, alert_id)
    assert (now["answer"], now["is_new"]) == (None, False)


def test_an_answer_that_changed_without_an_entry_is_refused(
    client: TestClient, session_factory: Factory
) -> None:
    alert_id = _strands(session_factory)
    answered = _answer(client, alert_id, "dismissed")

    with session_factory.begin() as session:
        session.get_one(Incident, UUID(alert_id)).answer = "confirmed"

    assert _refusal(client, answered) == CHANGED_SINCE
    assert _state(client, alert_id)["answer"] == "confirmed"
    assert ask(client, action="alert.undone")["total"] == 0


# --- Seen and new ---------------------------------------------------------------------------------


@pytest.mark.parametrize("seen", [True, False])
def test_a_dot_goes_back_and_can_be_put_back(
    client: TestClient, session_factory: Factory, seen: bool
) -> None:
    alert_id = _strands(session_factory)

    if not seen:
        _mark(client, alert_id, seen=True)

    before = _state(client, alert_id)
    marked = _mark(client, alert_id, seen=seen)
    after = _state(client, alert_id)
    word = "seen" if seen else "new"

    undone = _undone(client, marked)
    assert _state(client, alert_id) == before
    assert _summary(client, undone) == (
        f"Undid: Marked the alert Possible loose strands as {word}\n{_undoes(client, marked)}"
    )

    put_back = _undone(client, undone)
    assert _state(client, alert_id) == after
    assert _summary(client, put_back) == (
        f"Put back: Marked the alert Possible loose strands as {word}\n{_undoes(client, undone)}"
    )


def test_undoing_mark_as_new_lets_the_answer_hold_the_dot_again(
    client: TestClient, session_factory: Factory
) -> None:
    alert_id = _strands(session_factory)
    _answer(client, alert_id, "confirmed")
    _undone(client, _mark(client, alert_id, seen=False))
    assert _state(client, alert_id)["is_new"] is False

    # Taking back the answer that took the dot away returns it.
    _answer(client, alert_id, None)

    assert _state(client, alert_id)["is_new"] is True


def test_an_alert_that_came_back_since_stays_new(
    client: TestClient, session_factory: Factory
) -> None:
    camera = AlertCategory.CAMERA_INTERRUPTED
    [alert_id] = _report(session_factory, signal(camera, 0, key="camera:a"))
    seen = _mark(client, alert_id, seen=True)

    with session_factory.begin() as session:
        alerts.recovering(session, "camera:a", at(1))
        alerts.report(session, signal(camera, 3, key="camera:a"))

    assert _refusal(client, seen) == CHANGED_SINCE
    assert _state(client, alert_id)["is_new"] is True


def _mark_all(client: TestClient) -> str:
    done = client.post(f"{ALERTS}/seen", json={"as_of": utc_now().isoformat()})
    assert done.status_code == 200, done.text

    return _newest(client, "alerts.all_seen")


def test_all_alerts_that_were_marked_together_go_back_together(
    client: TestClient, session_factory: Factory
) -> None:
    ids = _report(
        session_factory,
        signal(AlertCategory.VISUAL_FAILURE, 0, attempt_id=uuid4()),
        signal(AlertCategory.PRINT_FINISHED, 1, attempt_id=uuid4()),
    )
    marked = _mark_all(client)

    undone = _undone(client, marked)

    assert [_state(client, one)["is_new"] for one in ids] == [True, True]
    assert _summary(client, undone) == (
        f"Undid: Marked 2 alerts as seen\n{_undoes(client, marked)}"
    )
    assert {item["id"] for item in entry(client, UUID(undone))["items"]} >= set(ids)

    _undone(client, undone)
    assert [_state(client, one)["is_new"] for one in ids] == [False, False]


def test_one_alert_that_changed_since_keeps_all_of_them(
    client: TestClient, session_factory: Factory
) -> None:
    ids = _report(
        session_factory,
        signal(AlertCategory.VISUAL_FAILURE, 0, attempt_id=uuid4()),
        signal(AlertCategory.PRINT_FINISHED, 1, attempt_id=uuid4()),
    )
    marked = _mark_all(client)
    _mark(client, ids[1], seen=False)

    assert _refusal(client, marked) == CHANGED_SINCE
    assert [_state(client, one)["is_new"] for one in ids] == [False, True]


def test_the_same_key_twice_makes_one_undo(client: TestClient, session_factory: Factory) -> None:
    alert_id = _strands(session_factory)
    marked, key = _mark(client, alert_id, seen=True), str(uuid4())

    first, repeat = _undo(client, marked, key), _undo(client, marked, key)

    assert (first.status_code, repeat.status_code) == (200, 200)
    assert repeat.json() == first.json()
    assert ask(client, action="alert.undone")["total"] == 1
    assert _state(client, alert_id)["is_new"] is True

    again = _undo(client, marked)
    assert (again.status_code, again.json()["code"]) == (409, "already_undone")


def test_a_preview_changes_nothing(client: TestClient, session_factory: Factory) -> None:
    alert_id = _strands(session_factory)
    answered = _answer(client, alert_id, "dismissed")
    before, entries = _state(client, alert_id), ask(client)["total"]

    preview = ask(client, f"/{answered}/undo")

    assert preview["changes"] == {"answer": {"from": "dismissed", "to": None}}
    assert (_state(client, alert_id), ask(client)["total"]) == (before, entries)


# --- Muting ---------------------------------------------------------------------------------------


def _kind(client: TestClient, kind: str) -> dict[str, Any]:
    kinds = client.get(f"{ALERTS}/kinds").json()["items"]

    return {name: value for name, value in _only(kinds, kind).items() if name != "version"}


def _only(kinds: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    [found] = [one for one in kinds if one["kind"] == kind]

    return found


def _choose(client: TestClient, kind: str, *, muted: bool, **until: Any) -> str:
    kinds = client.get(f"{ALERTS}/kinds").json()["items"]
    body = {"muted": muted, "version": _only(kinds, kind)["version"], **until}
    done = client.put(f"{ALERTS}/kinds/{kind}", json=body)
    assert done.status_code == 200, done.text

    return _newest(client, "alert_kind.muted" if muted else "alert_kind.unmuted")


def _tomorrow_at_seven() -> str:
    tomorrow = utc_now().astimezone(local_timezone()) + timedelta(days=1)

    return tomorrow.replace(hour=7, minute=0, second=0, microsecond=0).isoformat()


def test_a_muted_kind_goes_on_again_and_can_be_put_back(client: TestClient) -> None:
    before = _kind(client, "camera")
    muted = _choose(client, "camera", muted=True, until=_tomorrow_at_seven())
    while_muted = _kind(client, "camera")

    undone = _undone(client, muted)

    assert _kind(client, "camera") == before
    assert _summary(client, undone) == (
        f'Undid: Muted "Camera lost or back"\n{_undoes(client, muted)}'
    )
    assert entry(client, UUID(undone))["topic"] == "alerts"

    put_back = _undone(client, undone)

    assert _kind(client, "camera") == while_muted
    assert _summary(client, put_back) == (
        f'Put back: Muted "Camera lost or back"\nUntil tomorrow 07:00. {_undoes(client, undone)}'
    )


def test_a_kind_that_was_turned_on_is_muted_as_before(client: TestClient) -> None:
    _choose(client, "camera", muted=True, until=_tomorrow_at_seven())
    while_muted = _kind(client, "camera")
    turned_on = _choose(client, "camera", muted=False)

    undone = _undone(client, turned_on)

    assert _kind(client, "camera") == while_muted
    assert _summary(client, undone) == (
        'Undid: Turned "Camera lost or back" on again\n'
        f"Until tomorrow 07:00. {_undoes(client, turned_on)}"
    )


def test_a_mute_with_another_end_gives_the_earlier_end_back(client: TestClient) -> None:
    first = _choose(client, "camera", muted=True, until=_tomorrow_at_seven())
    with_end = _kind(client, "camera")
    for_good = _choose(client, "camera", muted=True)

    assert _refusal(client, first) == CHANGED_SINCE

    _undone(client, for_good)
    assert _kind(client, "camera") == with_end


def _days_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sources, "utc_now", lambda: utc_now() + timedelta(days=2))


def test_a_mute_that_is_over_has_nothing_to_undo(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    muted = _choose(client, "camera", muted=True, until=_tomorrow_at_seven())
    _days_pass(monkeypatch)

    assert _refusal(client, muted) == CHANGED_SINCE


def test_a_mute_whose_time_has_passed_does_not_come_back(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _choose(client, "camera", muted=True, until=_tomorrow_at_seven())
    turned_on = _choose(client, "camera", muted=False)
    _days_pass(monkeypatch)

    assert _refusal(client, turned_on) == "mute_end_passed"
    assert _kind(client, "camera")["muted"] is False


@pytest.mark.parametrize(
    ("is_turned_on_first", "reason"), [(False, CHANGED_SINCE), (True, "print_already_ended")]
)
def test_a_mute_until_the_end_of_a_print_does_not_outlive_it(
    client: TestClient, session_factory: Factory, is_turned_on_first: bool, reason: str
) -> None:
    with session_factory.begin() as session:
        print_id = running_print(session)

    last = _choose(client, "hours", muted=True, attempt_id=str(print_id))

    if is_turned_on_first:
        last = _choose(client, "hours", muted=False)

    _report(session_factory, signal(AlertCategory.PRINT_FINISHED, 1, attempt_id=print_id))

    assert _refusal(client, last) == reason
    assert _kind(client, "hours")["muted"] is False


def test_a_mute_until_the_end_of_a_running_print_comes_back(
    client: TestClient, session_factory: Factory
) -> None:
    with session_factory.begin() as session:
        print_id = running_print(session)

    _choose(client, "hours", muted=True, attempt_id=str(print_id))
    while_muted = _kind(client, "hours")
    turned_on = _choose(client, "hours", muted=False)

    undone = _undone(client, turned_on)

    assert _kind(client, "hours") == while_muted
    assert _summary(client, undone).endswith(
        f"\nUntil this print ends. {_undoes(client, turned_on)}"
    )
