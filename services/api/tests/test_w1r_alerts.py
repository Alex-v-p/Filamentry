"""What the owner's answers do to alerts: a note, a demo alert, muting and "Mark all as seen"."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.alerts import inbox
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal
from filamentry.alerts.models import Incident
from filamentry.core.clock import utc_now
from tests.test_alerts_support import at, signal
from tests.test_library_parts import wait_until_blocked
from tests.test_printer_fixes_support import confirm, log_print

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]


def _report(factory: Factory, finding: AlertSignal) -> UUID:
    with factory.begin() as session:
        return alerts.report(session, finding).incident_id


def _alert(client: TestClient, alert_id: UUID) -> dict[str, Any]:
    detail: dict[str, Any] = client.get(f"/api/v1/alerts/{alert_id}").json()

    return detail


# ── Only a result handles the alert of a failed print (D7) ─────────────────────────────────────


@pytest.fixture
def failed_print(client: TestClient, session_factory: Factory) -> tuple[dict[str, Any], UUID]:
    attempt = log_print(client, name="Hood", status="failed")
    finding = signal(AlertCategory.PRINTER_FAILURE, 0, attempt_id=UUID(attempt["id"]))

    return attempt, _report(session_factory, finding)


@pytest.mark.parametrize("form", [{"notes": "Stringing"}, {"elapsed_s": 5400}])
def test_a_note_or_a_duration_leaves_the_alert_of_a_failed_print_new(
    client: TestClient, failed_print: tuple[dict[str, Any], UUID], form: dict[str, Any]
) -> None:
    attempt, alert_id = failed_print

    assert confirm(client, attempt, **form).status_code == 200

    assert _alert(client, alert_id)["is_new"]
    assert client.get("/api/v1/alerts", params={"to_look_at": True}).json()["total"] == 1


def test_the_result_with_a_note_handles_it(
    client: TestClient, failed_print: tuple[dict[str, Any], UUID]
) -> None:
    attempt, alert_id = failed_print

    assert confirm(client, attempt, outcome="failed", notes="Stringing").status_code == 200

    assert not _alert(client, alert_id)["is_new"]


# ── "Looks fine" closes on the clock of the alert's source (N5) ────────────────────────────────


def _look_at(factory: Factory, printer_id: UUID, recorded_at: datetime | None) -> None:
    with factory.begin() as session:
        alerts.note_look(session, printer_id, recorded_at=recorded_at, next_look_after_s=2)


def _strands_on(factory: Factory, printer_id: UUID, *, simulated: bool = True) -> UUID:
    print_id = uuid4()
    key = f"visual:{print_id}:strands"

    return _report(
        factory,
        AlertSignal(
            finding_key=f"{key}:10",
            incident_key=key,
            category=AlertCategory.VISUAL_FAILURE,
            severity=signal(AlertCategory.VISUAL_FAILURE, 10).severity,
            title="Synthetic finding",
            detail="Synthetic detail.",
            observed_at=at(10),
            printer_id=printer_id,
            attempt_id=print_id,
            simulated=simulated,
        ),
    )


def _looks_fine(client: TestClient, alert_id: UUID) -> datetime:
    answered = client.post(f"/api/v1/alerts/{alert_id}/answer", json={"answer": "dismissed"})
    assert answered.status_code == 200, answered.text

    return datetime.fromisoformat(answered.json()["resolved_at"])


@pytest.mark.parametrize(("recording_at", "closed_at"), [(at(25), at(25)), (at(0), at(10))])
def test_a_demo_alert_closes_at_the_moment_of_the_recording(
    client: TestClient, session_factory: Factory, recording_at: datetime, closed_at: datetime
) -> None:
    """Never before it was seen, also when the recording started again."""
    printer_id = uuid4()
    _look_at(session_factory, printer_id, recording_at)
    alert_id = _strands_on(session_factory, printer_id)

    assert _looks_fine(client, alert_id) == closed_at


@pytest.mark.parametrize("simulated", [True, False])
def test_an_alert_of_a_printer_on_the_real_clock_closes_now(
    client: TestClient, session_factory: Factory, simulated: bool
) -> None:
    printer_id = uuid4()
    _look_at(session_factory, printer_id, None)
    # The recording of another printer says nothing about this one.
    _look_at(session_factory, uuid4(), at(25))
    before = utc_now()

    closed_at = _looks_fine(client, _strands_on(session_factory, printer_id, simulated=simulated))

    assert before <= closed_at <= utc_now()


# ── Muting until a print ends (m7) ─────────────────────────────────────────────────────────────


def _mute_until_end_of(client: TestClient, attempt_id: str) -> Any:
    body = {"muted": True, "version": 0, "attempt_id": attempt_id}

    return client.put("/api/v1/alerts/kinds/camera", json=body)


def test_muting_until_an_unknown_print_ends_is_refused(client: TestClient) -> None:
    refused = _mute_until_end_of(client, str(uuid4()))

    assert (refused.status_code, refused.json()["code"]) == (422, "print_not_running")
    assert not any(kind["muted"] for kind in client.get("/api/v1/alerts/kinds").json()["items"])


def test_muting_until_the_running_print_ends_works_until_its_result(client: TestClient) -> None:
    times = {"started_at": utc_now().isoformat(), "ended_at": None}
    running = log_print(client, name="Hood", status="started", **times)

    def is_camera_muted() -> bool:
        kinds = client.get("/api/v1/alerts/kinds").json()["items"]

        return bool(next(kind["muted"] for kind in kinds if kind["kind"] == "camera"))

    assert _mute_until_end_of(client, running["id"]).status_code == 200
    assert is_camera_muted()

    assert confirm(client, running, outcome="succeeded").status_code == 200
    assert not is_camera_muted()


# ── "Mark all as seen" beside the worker (N3) ──────────────────────────────────────────────────


def test_marking_all_as_seen_waits_for_a_look_that_closes_the_same_alerts(
    session_factory: Factory,
) -> None:
    """The look takes the alerts in the other order than their IDs."""
    camera = signal(AlertCategory.CAMERA_INTERRUPTED, 0)
    status = signal(AlertCategory.TELEMETRY_INTERRUPTED, 1)
    alert_ids = [_report(session_factory, camera), _report(session_factory, status)]

    def mark_all() -> int:
        with session_factory.begin() as session:
            return inbox.mark_all_seen(session, OWNER, as_of=utc_now())

    with ThreadPoolExecutor(max_workers=1) as pool:
        with session_factory.begin() as look:
            alerts.resolve(look, status.incident_key, at(5))
            marked = pool.submit(mark_all)
            wait_until_blocked(session_factory)
            alerts.resolve(look, camera.incident_key, at(5))

        assert marked.result(timeout=10) == 2

    with session_factory() as session:
        closed = [session.get_one(Incident, alert_id) for alert_id in alert_ids]
        assert all(alert.resolved_at == at(5) and alert.handled_at for alert in closed)
