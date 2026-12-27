"""Finding alerts in the inbox: the normal view, filters, search and marking (D7, "Inbox order")."""

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import (
    AlertCategory,
    AlertCode,
    AlertSignal,
    CameraProblem,
    Severity,
    SpoolSubject,
)
from filamentry.core.clock import utc_now
from filamentry.printer.contracts import AttemptOrigin, AttemptState, OwnerResult
from filamentry.printer.models import Attempt, Job, Printer
from tests.test_activity_history_support import ask

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]

VISUAL = AlertCategory.VISUAL_FAILURE
FAILED = AlertCategory.PRINTER_FAILURE
FINISHED = AlertCategory.PRINT_FINISHED
CAMERA = AlertCategory.CAMERA_INTERRUPTED
PAUSED = AlertCategory.NEEDS_ATTENTION

_CODES = {
    FAILED: AlertCode.PRINT_FAILED,
    FINISHED: AlertCode.PRINT_FINISHED,
    CAMERA: AlertCode.CAMERA_LOST,
    PAUSED: AlertCode.PRINTER_PAUSED,
    AlertCategory.PRINT_CANCELLED: AlertCode.PRINT_CANCELLED,
}


def _report(factory: Factory, category: AlertCategory, *, days_ago: float = 0, **more: Any) -> str:
    at = utc_now() - timedelta(days=days_ago)
    key = f"{category}:{more.get('attempt_id') or uuid4()}"

    with factory.begin() as session:
        reported = alerts.report(
            session,
            AlertSignal(
                finding_key=f"{key}:{at.isoformat()}",
                incident_key=key,
                category=category,
                severity=Severity.WARNING,
                title="",
                detail="",
                observed_at=at,
                code=_CODES.get(category),
                problem=CameraProblem.LOOSE_STRANDS if category is VISUAL else None,
                **more,
            ),
        )

        return str(reported.incident_id)


def _print(factory: Factory, label: str) -> Any:
    with factory.begin() as session:
        attempt = Attempt(
            origin=AttemptOrigin.MANUAL, state=AttemptState.ENDED_UNKNOWN, label=label
        )
        session.add(attempt)
        session.flush()

        return attempt.id


def _note(factory: Factory, attempt_id: Any, result: OwnerResult) -> None:
    """As the result form does."""
    with factory.begin() as session:
        session.get_one(Attempt, attempt_id).owner_result = result

        if result is not OwnerResult.UNKNOWN:
            alerts.handle_print_result(session, OWNER, attempt_id)


def _open(client: TestClient, alert_id: str) -> dict[str, Any]:
    opened: dict[str, Any] = client.get(f"/api/v1/inbox/{alert_id}").json()

    return opened


def _inbox(client: TestClient, **filters: Any) -> dict[str, Any]:
    answer = client.get("/api/v1/inbox", params=filters)
    assert answer.status_code == 200, answer.text
    page: dict[str, Any] = answer.json()

    return page


def _ids(page: dict[str, Any], group: str | None = None) -> list[str]:
    return [row["id"] for row in page["items"] if group in (None, row["group"])]


def _mark(client: TestClient, *alert_ids: str, seen: bool, periods: int = 1) -> dict[str, Any]:
    items = [{"id": alert_id, "periods": periods} for alert_id in alert_ids]
    answer = client.post("/api/v1/alerts/marks", json={"items": items, "seen": seen})
    assert answer.status_code == 200, answer.text
    marked: dict[str, Any] = answer.json()

    return marked


def test_the_most_important_one_is_large_and_the_next_takes_its_place(
    session_factory: Factory, client: TestClient
) -> None:
    paused = _report(session_factory, PAUSED)
    problem = _report(session_factory, VISUAL)
    failed = _report(session_factory, FAILED, days_ago=0.001, attempt_id=uuid4())
    finished = _report(session_factory, FINISHED, attempt_id=uuid4())

    page = _inbox(client)
    assert (_ids(page, "large"), page["to_look_at_count"]) == ([failed], 3)
    # Those to look at first, then the newest.
    assert _ids(page, "also") == [problem, paused, finished]

    _mark(client, failed, seen=True)
    assert _ids(_inbox(client), "large") == [problem]
    assert _ids(_inbox(client, to_look_at=True)) == [problem, paused]


def test_today_keeps_what_is_new_or_still_going_on_whatever_its_age(
    session_factory: Factory, client: TestClient
) -> None:
    old_finish = _report(session_factory, FINISHED, days_ago=4, attempt_id=uuid4())
    old_outage = _report(session_factory, CAMERA, days_ago=5)
    page = _inbox(client)

    assert set(_ids(page)) == {old_finish, old_outage}
    assert not any(row["is_today"] for row in page["items"])

    # A printer out of reach never leaves the page; a finished print does.
    marked = _mark(client, old_finish, old_outage, seen=True)
    page = _inbox(client)
    assert marked["changed"] == 2
    assert _ids(page) == [old_outage]
    assert (page["new_count"], page["has_any"]) == (0, True)


def test_a_kind_or_a_period_gives_one_list_with_counts_for_the_other_filters(
    session_factory: Factory, client: TestClient
) -> None:
    today = _report(session_factory, CAMERA)
    last_week = _report(session_factory, FINISHED, days_ago=6, attempt_id=uuid4())
    before = _report(session_factory, FINISHED, days_ago=20, attempt_id=uuid4())

    page = _inbox(client, when="7d")
    assert (_ids(page), page["has_groups"]) == ([today, last_week], False)
    page = _inbox(client, when="30d", kind=["ended"])
    counts = {one["kind"]: one["count"] for one in page["kind_counts"]}
    assert _ids(page) == [last_week, before]
    assert (counts["camera"], counts["ended"], counts["status"]) == (1, 2, 0)
    assert (page["total"], page["period_total"]) == (2, 3)

    day = (utc_now() - timedelta(days=20)).date().isoformat()
    next_day = (utc_now() - timedelta(days=19)).date().isoformat()
    assert _ids(_inbox(client, **{"from": day, "to": next_day})) == [before]
    refused = client.get("/api/v1/inbox", params={"from": next_day, "to": day})
    assert (refused.status_code, refused.json()["code"]) == (422, "days_reversed")


def test_a_muted_kind_is_only_found_by_its_filter(
    session_factory: Factory, client: TestClient
) -> None:
    lost = _report(session_factory, CAMERA)
    client.put("/api/v1/alerts/kinds/camera", json={"muted": True, "version": 0})

    page = _inbox(client)
    assert (page["items"], page["new_count"]) == ([], 0)
    [row] = _inbox(client, kind="camera")["items"]
    assert (row["id"], row["status"]) == (lost, "muted")


def test_every_word_is_found_in_the_alert_or_the_names_of_now(
    session_factory: Factory, client: TestClient
) -> None:
    attempt_id = _print(session_factory, "Café sign")
    failed = _report(session_factory, FAILED, attempt_id=attempt_id)
    _report(session_factory, FAILED, attempt_id=_print(session_factory, "Cable comb"))

    page = _inbox(client, when="all", q="CAFE failed")
    assert (_ids(page), page["has_groups"]) == ([failed], False)
    assert page["items"][0]["title"] == "Café sign failed"
    assert _inbox(client, when="all", q="cafe comb")["total"] == 0

    with session_factory.begin() as session:
        session.get_one(Attempt, attempt_id).label = "Door sign"

    [renamed] = _inbox(client, when="all", q="door")["items"]
    assert renamed["title"] == "Door sign failed"


def test_a_filament_alert_is_found_by_the_code_of_its_spool(
    session_factory: Factory, client: TestClient
) -> None:
    about = SpoolSubject(spool_id=uuid4(), name="White", code="W-02")

    with session_factory.begin() as session:
        alerts.report_reminder(session, uuid4(), about, None, utc_now())

    [row] = _inbox(client, when="all", q="w-02")["items"]
    assert (row["title"], row["action"]) == ("Weigh White W-02 now", "weigh_spool")


def test_marking_several_is_one_entry_that_can_be_undone(
    session_factory: Factory, client: TestClient
) -> None:
    first = _report(session_factory, CAMERA)
    second = _report(session_factory, FINISHED, attempt_id=uuid4())

    seen = _mark(client, first, second, seen=True)
    assert (seen["changed"], _inbox(client)["new_count"]) == (2, 0)
    # The same again changes nothing and gives no second message.
    assert _mark(client, first, second, seen=True) == {
        "changed": 0,
        "left_alone": [],
        "event_id": None,
    }

    undone = client.post(f"/api/v1/activity/{seen['event_id']}/undo")
    assert undone.status_code == 200, undone.text
    assert _inbox(client)["new_count"] == 2

    _mark(client, first, second, seen=True)
    new = _mark(client, first, second, seen=False)
    [entry] = ask(client, action="alerts.marked_new")["items"]
    assert entry["summary"].startswith("Marked 2 alerts as new\n")
    assert client.post(f"/api/v1/activity/{new['event_id']}/undo").status_code == 200
    assert _inbox(client)["new_count"] == 0


def test_marking_as_new_keeps_the_answer_and_never_makes_it_large_again(
    session_factory: Factory, client: TestClient
) -> None:
    problem = _report(session_factory, VISUAL, attempt_id=uuid4())
    client.post(f"/api/v1/alerts/{problem}/answer", json={"answer": "confirmed"})
    _mark(client, problem, seen=False)
    page = _inbox(client)
    [row] = page["items"]

    assert (row["is_new"], row["status"], row["group"]) == (True, "saw_it_too", "also")
    assert (page["new_count"], page["to_look_at_count"]) == (1, 0)


def test_an_opened_alert_has_its_answer_also_while_its_kind_is_muted(
    session_factory: Factory, client: TestClient
) -> None:
    problem = _report(session_factory, VISUAL, attempt_id=uuid4())
    assert _open(client, problem)["answer"] is None

    client.post(f"/api/v1/alerts/{problem}/answer", json={"answer": "confirmed"})
    muted = client.put("/api/v1/alerts/kinds/possible_problem", json={"muted": True, "version": 0})
    assert muted.status_code == 200, muted.text
    opened = _open(client, problem)

    assert (opened["status"], opened["answer"]) == ("muted", "confirmed")


def test_a_noted_result_handles_the_end_and_leaves_the_camera_alone(
    session_factory: Factory, client: TestClient
) -> None:
    attempt_id = _print(session_factory, "Label")
    failed = _report(session_factory, FAILED, attempt_id=attempt_id)
    problem = _report(session_factory, VISUAL, attempt_id=attempt_id)

    with session_factory.begin() as session:
        alerts.handle_print_result(session, OWNER, attempt_id)

    rows = {row["id"]: row for row in _inbox(client)["items"]}
    assert (rows[failed]["status"], rows[failed]["action"]) == ("result_noted", "show_print")
    assert rows[problem]["is_new"] and rows[problem]["status"] == "to_look_at"


def test_a_cancelled_print_is_a_quiet_row(session_factory: Factory, client: TestClient) -> None:
    attempt_id = _print(session_factory, "Label")
    _report(session_factory, AlertCategory.PRINT_CANCELLED, attempt_id=attempt_id)
    page = _inbox(client)
    [row] = page["items"]

    assert (page["new_count"], row["is_new"]) == (0, False)
    assert (row["title"], row["action"]) == ("Label was cancelled", "enter_filament")


def test_an_alert_that_does_not_exist_is_not_found(client: TestClient) -> None:
    assert client.get(f"/api/v1/inbox/{uuid4()}").status_code == 404


def test_a_camera_alert_says_the_result_that_was_noted(
    session_factory: Factory, client: TestClient
) -> None:
    attempt_id = _print(session_factory, "Label")
    problem = _report(session_factory, VISUAL, attempt_id=attempt_id)
    _note(session_factory, attempt_id, OwnerResult.UNKNOWN)
    assert _open(client, problem)["result_noted"] is None

    _note(session_factory, attempt_id, OwnerResult.GOOD)
    opened = _open(client, problem)

    # Its own answer and dot stay.
    assert opened["result_noted"] == "good"
    assert (opened["is_new"], opened["status"]) == (True, "to_look_at")


def test_a_cancelled_print_with_its_filament_entered_shows_the_print(
    session_factory: Factory, client: TestClient
) -> None:
    attempt_id = _print(session_factory, "Label")
    cancelled = _report(session_factory, AlertCategory.PRINT_CANCELLED, attempt_id=attempt_id)
    assert _open(client, cancelled)["action"] == "enter_filament"

    _note(session_factory, attempt_id, OwnerResult.CANCELLED)
    opened = _open(client, cancelled)
    assert (opened["action"], opened["result_noted"]) == ("show_print", "cancelled")


def _observed_print(session: Session, printer: Printer, name: str, state: AttemptState) -> Attempt:
    now = utc_now()
    job = Job(
        printer_id=printer.id,
        external_id=name,
        occurrence=1,
        label=name,
        first_seen_at=now,
        last_seen_at=now,
        last_state="printing",
    )
    session.add(job)
    session.flush()
    has_ended = state is not AttemptState.RUNNING
    attempt = Attempt(
        printer_id=printer.id,
        observed_job_id=job.id,
        origin=AttemptOrigin.OBSERVED,
        state=state,
        label=name,
        started_at=now - timedelta(hours=1),
        ended_after=now - timedelta(minutes=10) if has_ended else None,
        ended_by=now - timedelta(minutes=5) if has_ended else None,
    )
    session.add(attempt)
    session.flush()

    return attempt


def test_the_alert_of_an_ended_print_does_not_take_what_the_printer_says_now(
    session_factory: Factory, client: TestClient
) -> None:
    with session_factory.begin() as session:
        now = utc_now().isoformat()
        printer = Printer(
            key="scripted",
            provider="scripted",
            display_name="Test printer",
            simulated=False,
            verified_hardware=False,
            capabilities={},
            signals={
                "status": {"value": "printing", "observed_at": now, "reported": "fresh"},
                "progress": {"value": 20, "observed_at": now, "reported": "fresh"},
            },
            last_observed_at=utc_now(),
        )
        session.add(printer)
        session.flush()
        ended = _observed_print(session, printer, "Print A", AttemptState.FAILED).id
        running = _observed_print(session, printer, "Print B", AttemptState.RUNNING).id
        printer_id = printer.id

    of_ended = _report(session_factory, VISUAL, attempt_id=ended, printer_id=printer_id)
    of_running = _report(session_factory, VISUAL, attempt_id=running, printer_id=printer_id)
    of_none = _report(session_factory, CAMERA, printer_id=printer_id)

    opened = _open(client, of_ended)
    assert opened["printer"] is None
    # Nobody saw the end itself: both sides of it are given.
    assert opened["print_of_alert"]["state"] == "failed"
    assert opened["print_of_alert"]["ended_after"] < opened["print_of_alert"]["ended_by"]

    opened = _open(client, of_running)
    assert (opened["printer"]["state"], opened["printer"]["percent"]) == ("printing", 20)
    assert opened["print_of_alert"] == {"state": "running", "ended_after": None, "ended_by": None}

    opened = _open(client, of_none)
    assert opened["printer"]["percent"] == 20 and opened["print_of_alert"] is None


@pytest.mark.parametrize("was_seen", [False, True])
def test_a_result_that_is_taken_back_leaves_the_alert_as_it_was(
    session_factory: Factory, client: TestClient, was_seen: bool
) -> None:
    attempt_id = _print(session_factory, "Label")
    failed = _report(session_factory, FAILED, attempt_id=attempt_id)

    if was_seen:
        _mark(client, failed, seen=True)

    before = _open(client, failed)
    count_before = _inbox(client)["new_count"]
    _note(session_factory, attempt_id, OwnerResult.GOOD)
    assert _open(client, failed)["status"] == "result_noted"

    for _ in range(2):
        with session_factory.begin() as session:
            session.get_one(Attempt, attempt_id).owner_result = None
            alerts.print_result_taken_back(session, attempt_id)

    assert _open(client, failed) == before
    assert (before["is_new"], before["is_to_look_at"]) == (not was_seen, not was_seen)
    assert _inbox(client)["new_count"] == count_before
