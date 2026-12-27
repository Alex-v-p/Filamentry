"""Undoing answers, dots and muted kinds from the history (D9, "Undo"; D7, "Muting")."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from filamentry.activity.contracts import CHANGED_SINCE, OWNER, ActivityEvent, UndoRule
from filamentry.activity.sentences import moment
from filamentry.alerts import service as alerts
from filamentry.alerts import sources
from filamentry.alerts.contracts import AlertCategory, AlertSignal
from filamentry.alerts.models import Incident
from filamentry.core.clock import local_timezone, utc_now
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt
from tests.test_activity_history_support import ACTIVITY, Factory, ask, entry, record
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


def _refused(client: TestClient, event_id: str) -> dict[str, Any]:
    """The reason with its facts, which the preview gives too."""
    preview = client.get(f"{ACTIVITY}/{event_id}/undo")
    refused = _undo(client, event_id)
    assert (preview.status_code, refused.status_code) == (409, 409)
    assert preview.json()["context"] == refused.json()["context"]
    assert refused.json()["code"] == "cannot_be_undone"

    context: dict[str, Any] = refused.json()["context"]

    return context


def _refusal(client: TestClient, event_id: str) -> str:
    return str(_refused(client, event_id)["reason"])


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


def test_the_preview_says_what_happens_in_words(
    client: TestClient, session_factory: Factory, it_is: Callable[[str], None]
) -> None:
    def detail(event_id: str) -> str:
        return str(ask(client, f"/{event_id}/undo")["facts"]["detail"])

    alert_id = _strands(session_factory)
    assert detail(_mark(client, alert_id, seen=True)) == "Seen to new."
    assert detail(_mark(client, alert_id, seen=False)) == "New to seen."
    assert detail(_answer(client, alert_id, "dismissed")) == "Looks fine to not answered."

    it_is("18:00")
    until = _local("07:00", day=16).isoformat()
    assert detail(_choose(client, "camera", muted=True, until=until)) == "On again."
    assert detail(_choose(client, "camera", muted=False)) == "Muted until tomorrow 07:00."

    _choose(client, "status", muted=True)
    assert detail(_choose(client, "status", muted=False)) == "Muted."


def test_a_result_that_was_noted_since_keeps_the_dot_away(
    client: TestClient, session_factory: Factory
) -> None:
    print_id = uuid4()
    finished = signal(AlertCategory.PRINT_FINISHED, 0, attempt_id=print_id)
    [alert_id] = _report(session_factory, finished)
    seen = _mark(client, alert_id, seen=True)

    with session_factory.begin() as session:
        alerts.handle_print_result(session, OWNER, print_id)

    assert _refusal(client, seen) == CHANGED_SINCE
    assert _state(client, alert_id)["is_new"] is False


@pytest.mark.xfail(
    strict=True, reason="A3: the list offers Undo for entries from before undo was built"
)
@pytest.mark.parametrize(
    ("action", "facts"), [("alert.seen", {}), ("alert_kind.muted", {"kind": "camera"})]
)
def test_an_entry_from_before_undo_was_built_offers_none(
    client: TestClient, session_factory: Factory, action: str, facts: dict[str, Any]
) -> None:
    [old] = record(
        session_factory,
        ActivityEvent(
            OWNER,
            action,
            "alert",
            None,
            "Synthetic entry",
            changes={"seen": {"from": False, "to": True}},
            facts=facts,
            undo=UndoRule(possible=True),
        ),
    )

    assert entry(client, old)["undo"]["reason"] == "not_offered"
    assert _refusal(client, str(old)) == "not_offered"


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


# --- Muting that is over (D9, criterion 63) -----------------------------------------------------

ON = {"muted": False, "muted_until": None, "until_attempt_id": None}


def _local(clock_time: str, day: int = 15) -> datetime:
    return datetime.fromisoformat(f"2026-01-{day}T{clock_time}").replace(tzinfo=local_timezone())


@pytest.fixture
def it_is(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    """Sets the clock that a mute counts by."""

    def set_clock(clock_time: str) -> None:
        monkeypatch.setattr(sources, "utc_now", lambda: _local(clock_time).astimezone(UTC))

    return set_clock


def _kind_now(context: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in context["kind_now"].items() if name != "now"}


def test_undo_mutes_again_until_the_same_time_while_that_lies_ahead(
    client: TestClient, it_is: Callable[[str], None]
) -> None:
    it_is("18:00")
    _choose(client, "camera", muted=True, until=_local("18:30").isoformat())
    it_is("18:20")
    turned_on = _choose(client, "camera", muted=False)

    it_is("18:25")
    _undone(client, turned_on)

    now = _kind(client, "camera")
    assert now["muted"] is True
    assert datetime.fromisoformat(now["muted_until"]) == _local("18:30")


def test_a_mute_whose_time_has_passed_does_not_come_back(
    client: TestClient, it_is: Callable[[str], None]
) -> None:
    it_is("18:00")
    _choose(client, "camera", muted=True, until=_local("18:30").isoformat())
    it_is("18:20")
    turned_on = _choose(client, "camera", muted=False)

    it_is("18:35")
    context = _refused(client, turned_on)

    assert context["reason"] == "mute_end_passed"
    assert _kind_now(context) == ON
    assert datetime.fromisoformat(context["kind_now"]["now"]) == _local("18:35")
    assert _kind(client, "camera")["muted"] is False


def test_a_mute_that_ended_by_itself_has_a_reason_of_its_own(
    client: TestClient, it_is: Callable[[str], None]
) -> None:
    it_is("18:00")
    muted = _choose(client, "camera", muted=True, until=_local("18:30").isoformat())

    it_is("18:35")

    # Time passing makes no entry, so the row still offers it.
    assert entry(client, UUID(muted))["undo"]["availability"] == "possible"
    assert _refusal(client, muted) == "mute_ended"


@pytest.mark.parametrize("has_end", [True, False])
def test_a_changed_mute_stays_when_the_earlier_one_is_over(
    client: TestClient, it_is: Callable[[str], None], has_end: bool
) -> None:
    it_is("18:00")
    _choose(client, "camera", muted=True, until=_local("18:30").isoformat())
    until = {"until": _local("07:00", day=16).isoformat()} if has_end else {}
    changed = _choose(client, "camera", muted=True, **until)
    while_muted = _kind(client, "camera")

    it_is("18:35")
    context = _refused(client, changed)

    assert context["reason"] == "mute_end_passed"
    now = _kind_now(context)
    assert (now["muted"], now["until_attempt_id"]) == (True, None)

    if has_end:
        assert datetime.fromisoformat(now["muted_until"]) == _local("07:00", day=16)
    else:
        assert now["muted_until"] is None

    assert _kind(client, "camera") == while_muted


def test_a_mute_until_a_print_ends_stays_when_the_earlier_one_is_over(
    client: TestClient, session_factory: Factory, it_is: Callable[[str], None]
) -> None:
    with session_factory.begin() as session:
        print_id = running_print(session)

    it_is("18:00")
    _choose(client, "hours", muted=True, until=_local("18:30").isoformat())
    changed = _choose(client, "hours", muted=True, attempt_id=str(print_id))

    it_is("18:35")
    context = _refused(client, changed)

    assert context["reason"] == "mute_end_passed"
    assert _kind_now(context) == {
        "muted": True,
        "muted_until": None,
        "until_attempt_id": str(print_id),
    }


def test_a_print_that_is_not_running_any_more_is_a_reason_too(
    client: TestClient, session_factory: Factory, it_is: Callable[[str], None]
) -> None:
    """Without an alert about its end, such as a print that was merged into another one."""
    # The preview and the refusal both give the time, so the clock stands still.
    it_is("18:00")

    with session_factory.begin() as session:
        print_id = running_print(session)

    _choose(client, "hours", muted=True, attempt_id=str(print_id))
    turned_on = _choose(client, "hours", muted=False)

    with session_factory.begin() as session:
        session.get_one(Attempt, print_id).state = AttemptState.ENDED_UNKNOWN

    context = _refused(client, turned_on)

    assert context["reason"] == "print_not_running"
    assert _kind_now(context) == ON


@pytest.mark.parametrize(
    ("is_turned_on_first", "reason"), [(False, "mute_ended"), (True, "print_already_ended")]
)
def test_a_mute_until_the_end_of_a_print_does_not_outlive_it(
    client: TestClient,
    session_factory: Factory,
    it_is: Callable[[str], None],
    is_turned_on_first: bool,
    reason: str,
) -> None:
    it_is("18:00")

    with session_factory.begin() as session:
        print_id = running_print(session)

    last = _choose(client, "hours", muted=True, attempt_id=str(print_id))

    if is_turned_on_first:
        last = _choose(client, "hours", muted=False)

    _report(session_factory, signal(AlertCategory.PRINT_FINISHED, 1, attempt_id=print_id))

    assert _refusal(client, last) == reason
    assert _kind(client, "hours")["muted"] is False


@pytest.mark.parametrize("is_paused", [False, True])
def test_a_mute_until_the_end_of_a_running_print_comes_back(
    client: TestClient, session_factory: Factory, is_paused: bool
) -> None:
    """A print that is paused at the printer is still running: only its alert says so."""
    with session_factory.begin() as session:
        print_id = running_print(session)

    if is_paused:
        _report(session_factory, signal(AlertCategory.NEEDS_ATTENTION, 1, attempt_id=print_id))

    _choose(client, "hours", muted=True, attempt_id=str(print_id))
    while_muted = _kind(client, "hours")
    turned_on = _choose(client, "hours", muted=False)

    undone = _undone(client, turned_on)

    assert _kind(client, "hours") == while_muted
    assert _summary(client, undone).endswith(
        f"\nUntil this print ends. {_undoes(client, turned_on)}"
    )
