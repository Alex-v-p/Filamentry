"""The handover recording, watched step by step (T9, A21, A22)."""

from datetime import timedelta
from threading import Thread
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.models import ActivityRecord
from filamentry.activity.sentences import moment
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, PrinterSource
from filamentry.core.clock import utc_now
from filamentry.core.signals import SignalState
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import AttemptState
from filamentry.printer.jobs import finish_pauses
from filamentry.printer.models import Observation as ObservationRow
from filamentry.printer.models import Printer
from filamentry.printer.observer import Observation
from tests.test_printer_support import (
    Others,
    attempts_of,
    findings_of,
    incidents_of,
    others,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = ["others", "printer_settings", "replay_requests"]


def _bench(client: TestClient) -> dict[str, Any]:
    printers = client.get("/api/v1/printer/printers").json()["items"]

    bench: dict[str, Any] = next(item for item in printers if item["provider"] == "replay")

    return bench


def _watch(factory: sessionmaker[Session], rounds: int, loop: Observation | None = None) -> None:
    loop = loop or Observation()

    for _ in range(rounds):
        loop.run(factory)


def test_each_step_shows_only_what_is_known_then(
    client: TestClient,
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    loop = Observation()
    seen = []

    for _ in range(13):
        loop.run(session_factory)
        seen.append(_bench(client))

    assert seen[0]["status"]["value"] == "idle"
    assert seen[0]["progress_pct"]["value"] is None

    # Camera gone at step 4 while telemetry goes on.
    assert seen[4]["camera"]["state"] == SignalState.UNAVAILABLE
    assert seen[4]["camera"]["has_frame"] is False
    assert seen[4]["capabilities"]["camera"] == "temporarily_missing"
    assert seen[4]["nozzle_c"] == seen[4]["nozzle_c"] | {"state": "fresh", "value": 205}

    # Telemetry gone at step 5: nothing is invented, the last word is kept apart.
    assert seen[5]["status"]["state"] == SignalState.UNAVAILABLE
    assert seen[5]["status"]["value"] is None
    assert seen[5]["progress_pct"]["value"] is None
    assert seen[5]["printer_eta_at"] is None
    assert seen[5]["last_known"]["status"] == "printing"
    assert seen[5]["last_known"]["age_s"] >= 300
    assert seen[5]["camera"]["state"] == SignalState.FRESH

    # Step 8 is a short gap: stale, and nobody claims the print stopped.
    assert seen[8]["status"]["state"] == SignalState.STALE
    assert seen[8]["active_attempt_id"] == seen[7]["active_attempt_id"]
    assert seen[9]["active_attempt_id"] is None

    first, second = attempts_of(session_factory)
    assert (first.state, second.state) == (AttemptState.FAILED, AttemptState.SUCCEEDED)
    assert first.simulated and second.simulated
    # The first ended while there was no status, the second was seen from start to end.
    assert first.elapsed_s is None and second.elapsed_s == 1800
    assert first.usage_lines == [] and not first.usage_confirmed
    assert others.settlements == []


def test_replaying_twice_with_a_restart_changes_nothing(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    _watch(session_factory, 13)
    first_run = [(item.id, item.state, item.version) for item in attempts_of(session_factory)]

    # Rewind the cursor and start a new worker: every step is delivered again.
    with session_factory.begin() as session:
        for printer in session.scalars(select(Printer)):
            printer.provider_state = {}

    _watch(session_factory, 13)

    assert [(a.id, a.state, a.version) for a in attempts_of(session_factory)] == first_run

    (strands,) = [
        incident
        for incident in incidents_of(session_factory, AlertCategory.VISUAL_FAILURE)
        if incident.incident_key.endswith("strands-A")
    ]
    assert findings_of(session_factory, strands.id) == 2
    assert len(incidents_of(session_factory, AlertCategory.PRINTER_FAILURE)) == 1
    assert len(incidents_of(session_factory, AlertCategory.PRINT_FINISHED)) == 1
    assert len(incidents_of(session_factory, AlertCategory.TEMPERATURE)) == 1
    assert len(incidents_of(session_factory, AlertCategory.FINISH_SHIFTED)) == 1

    # An outage that returns soon stays the same alert (tests/test_alerts_replay.py).
    camera = incidents_of(session_factory, AlertCategory.CAMERA_INTERRUPTED)
    telemetry = incidents_of(session_factory, AlertCategory.TELEMETRY_INTERRUPTED)
    assert len(camera) == 1 and len(telemetry) == 1
    assert all(incident.resolved_at for incident in camera + telemetry)


def test_judging_a_camera_finding_changes_no_print_and_no_filament(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    loop = Observation()
    _watch(session_factory, 8, loop)
    before = [(item.id, item.state, item.version) for item in attempts_of(session_factory)]
    strands = [
        incident
        for incident in incidents_of(session_factory, AlertCategory.VISUAL_FAILURE)
        if incident.incident_key.endswith("strands-A")
    ]

    # Closing the incident is the one judgement the alerts service offers so far.
    with session_factory.begin() as session:
        alerts.resolve(session, strands[0].incident_key, strands[0].last_observed_at)

    assert [(a.id, a.state, a.version) for a in attempts_of(session_factory)] == before
    assert [state for _, state, _ in before] == [AttemptState.RUNNING]
    assert others.settlements == [] and others.awaiting == [] and others.unlinked == []


def test_the_replay_is_only_read_and_never_ahead(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    loop = Observation()

    for step in range(4):
        replay_requests.clear()
        loop.run(session_factory)
        asked = [int(r.url.params["step"]) for r in replay_requests if "step" in r.url.params]

        assert max(asked) == step
        assert {request.method for request in replay_requests} == {"GET"}
        assert not any("replay" in r.url.path or "history" in r.url.path for r in replay_requests)


def test_two_workers_on_one_step_make_one_record(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FILAMENTRY_PRINTER_REPLAY_STEP_S", "3600")
    get_printer_settings.cache_clear()
    workers = [Thread(target=Observation().run, args=(session_factory,)) for _ in range(2)]

    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    with session_factory() as session:
        bench = session.scalars(select(Printer).where(Printer.key == "replay-bench")).one()
        rows = session.scalar(
            select(func.count(ObservationRow.id)).where(ObservationRow.printer_id == bench.id)
        )

    assert rows == 1


def test_a_quiet_feed_turns_stale_then_unavailable(
    client: TestClient,
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    _watch(session_factory, 2)
    states = []

    for silence_s in (0, 45, 200):
        with session_factory.begin() as session:
            for printer in session.scalars(select(Printer).where(Printer.key == "replay-bench")):
                assert printer.clock_wall_at is not None
                printer.clock_wall_at -= timedelta(seconds=silence_s)

        states.append(_bench(client)["status"]["state"])

    assert states == ["fresh", "stale", "unavailable"]


def test_the_basic_printer_says_unknown_or_unsupported(
    client: TestClient,
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    _watch(session_factory, 1)
    printers = client.get("/api/v1/printer/printers").json()["items"]
    basic = next(item for item in printers if item["provider"] == "replay-basic")

    assert basic["status"]["value"] == "idle"
    assert basic["nozzle_c"] == basic["nozzle_c"] | {"state": "unknown", "value": None}
    assert basic["channels"]["state"] == SignalState.UNSUPPORTED
    assert basic["camera"]["state"] == SignalState.UNSUPPORTED
    frame = client.get(f"/api/v1/printer/printers/{basic['id']}/camera/frame")
    assert (frame.status_code, frame.json()["code"]) == (404, "camera_unsupported")


def test_pausing_stops_looking_and_raises_no_outage(
    client: TestClient,
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    loop = Observation()
    loop.run(session_factory)

    for item in client.get("/api/v1/printer/printers").json()["items"]:
        url = f"/api/v1/printer/printers/{item['id']}/monitoring"
        assert client.put(url, json={"paused": True}).json()["monitoring_paused"]

    replay_requests.clear()
    loop.run(session_factory)

    assert replay_requests == []
    assert incidents_of(session_factory, AlertCategory.TELEMETRY_INTERRUPTED) == []


@pytest.mark.parametrize("still_followed", [True, False], ids=["watching", "source-off"])
def test_a_simulated_printer_pause_ends_and_only_records_a_resume_if_followed(
    client: TestClient,
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
    still_followed: bool,
) -> None:
    Observation().run(session_factory)
    printer_id = _bench(client)["id"]
    url = f"/api/v1/printer/printers/{printer_id}/monitoring"
    until = utc_now() + timedelta(hours=1)

    assert client.put(url, json={"paused": True, "paused_until": until.isoformat()}).is_success
    finish_pauses(session_factory)
    with session_factory() as session:
        assert (
            session.scalar(
                select(ActivityRecord.id).where(
                    ActivityRecord.action == "printer.monitoring_resumed"
                )
            )
            is None
        )

    if not still_followed:
        monkeypatch.setattr(alerts, "printer_source", lambda _: PrinterSource.OFF)

    monkeypatch.setattr("filamentry.printer.service.utc_now", lambda: until)
    finish_pauses(session_factory)
    finish_pauses(session_factory)

    with session_factory() as session:
        printer = session.get_one(Printer, UUID(printer_id))
        assert not printer.paused_by_owner
        assert printer.paused_until is None
        entries = session.scalars(
            select(ActivityRecord)
            .where(
                ActivityRecord.action.in_(
                    ("printer.monitoring_resumed", "printer.monitoring_paused")
                )
            )
            .order_by(ActivityRecord.occurred_at)
        ).all()

    paused, *remaining = entries
    assert paused.summary == f"Paused monitoring until {moment(until)}"

    if not still_followed:
        assert remaining == []
        return

    [resumed] = remaining
    assert resumed.summary == "Started monitoring again"
    assert resumed.actor_type == "app"
    assert resumed.occurred_at == until
