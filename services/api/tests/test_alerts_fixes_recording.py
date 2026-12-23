"""The clock of the real demo: a recording beside a demo printer without one (I413, D9)."""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts import service as alerts
from filamentry.alerts import sources
from filamentry.alerts.contracts import AlertCategory, AlertSignal, Severity
from filamentry.alerts.models import PrinterLook
from filamentry.core.clock import utc_now
from filamentry.printer import replay
from filamentry.printer.models import Printer
from filamentry.printer.observer import Observation
from tests.test_alerts_replay import _outages
from tests.test_printer_support import (
    START,
    Others,
    incidents_of,
    others,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = ["others", "printer_settings", "replay_requests"]

STATUS = AlertCategory.TELEMETRY_INTERRUPTED
LAST_STEP = 12

Watch = Callable[[int], None]


@pytest.fixture
def demo(others: Others, replay_requests: list[httpx.Request]) -> None:
    """Both demo printers, served without a network."""


@pytest.fixture
def watch(session_factory: sessionmaker[Session], demo: None) -> Watch:
    loop = Observation()

    def rounds(count: int) -> None:
        for _ in range(count):
            _look_now(session_factory)
            loop.run(session_factory)

    return rounds


def _look_now(factory: sessionmaker[Session]) -> None:
    """A failed round backs off; the test does not wait for it."""
    with factory.begin() as session:
        for printer in session.scalars(select(Printer)):
            printer.retry_after = None
            printer.camera_retry_after = None


def _time_passes(factory: sessionmaker[Session], seconds: float) -> None:
    earlier = timedelta(seconds=seconds)

    with factory.begin() as session:
        for printer in session.scalars(select(Printer)):
            if printer.clock_wall_at is not None:
                printer.clock_wall_at -= earlier

        for look in session.scalars(select(PrinterLook)):
            look.looked_at -= earlier


def _replay_is_away(factory: sessionmaker[Session], rounds: int, *, every_s: int = 10) -> None:
    """A worker that can't reach the replay container."""

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("synthetic")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            replay,
            "_client",
            lambda url, settings: httpx.Client(base_url=url, transport=httpx.MockTransport(refuse)),
        )
        loop = Observation()

        for _ in range(rounds):
            _time_passes(factory, every_s)
            _look_now(factory)
            loop.run(factory)


def _recording(factory: sessionmaker[Session]) -> datetime | None:
    with factory() as session:
        return sources.clocks(session).recording


def _last_step_at(factory: sessionmaker[Session]) -> datetime | None:
    with factory() as session:
        return session.scalars(select(Printer.clock_at).where(Printer.key == "replay-bench")).one()


def _items(client: TestClient, **params: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = client.get("/api/v1/alerts", params=params).json()["items"]

    return items


def _mark_all_seen(client: TestClient) -> None:
    client.post(
        "/api/v1/alerts/seen",
        json={"as_of": utc_now().isoformat()},
        headers={"Idempotency-Key": str(uuid4())},
    )


def _report_own(factory: sessionmaker[Session], title: str, observed_at: datetime) -> None:
    attempt_id = uuid4()

    with factory.begin() as session:
        alerts.report(
            session,
            AlertSignal(
                finding_key=str(attempt_id),
                incident_key=str(attempt_id),
                category=AlertCategory.PRINT_FINISHED,
                severity=Severity.INFO,
                title=title,
                detail="Synthetic detail.",
                observed_at=observed_at,
                attempt_id=attempt_id,
            ),
        )


def test_the_clock_is_that_of_the_recording_at_every_step(
    session_factory: sessionmaker[Session], watch: Watch
) -> None:
    for _ in range(LAST_STEP + 1):
        watch(1)
        now = _recording(session_factory)

        assert now is not None and now.date() == START.date()
        assert now == _last_step_at(session_factory)


def test_handled_demo_alerts_stay_in_today_and_stand_by_age_between_own_ones(
    client: TestClient, session_factory: sessionmaker[Session], watch: Watch
) -> None:
    watch(LAST_STEP + 1)
    demo_count = len(_items(client))
    now = utc_now()
    _report_own(session_factory, "Half an hour ago", now - timedelta(minutes=30))
    _report_own(session_factory, "Yesterday", now - timedelta(days=1))
    _mark_all_seen(client)

    today = [item["title"] for item in _items(client, today=True)]
    everything = [item["title"] for item in _items(client)]

    assert demo_count > 3
    # Just after midnight the half hour is yesterday too, so only the demo ones are counted.
    assert len([title for title in today if title != "Half an hour ago"]) == demo_count
    assert "Yesterday" not in today
    assert 0 < everything.index("Half an hour ago") < demo_count
    assert everything[-1] == "Yesterday"


def test_a_mute_for_an_hour_of_the_recording_is_accepted(
    client: TestClient, session_factory: sessionmaker[Session], watch: Watch
) -> None:
    watch(8)
    now = _recording(session_factory)
    assert now is not None

    body = {"muted": True, "until": (now + timedelta(hours=1)).isoformat(), "version": 0}
    answer = client.put("/api/v1/alerts/kinds/camera", json=body)

    assert answer.status_code == 200


def test_the_recording_stands_still_while_it_cannot_be_read(
    session_factory: sessionmaker[Session], watch: Watch
) -> None:
    watch(3)
    before = _recording(session_factory)

    _time_passes(session_factory, 8 * 3600)
    _replay_is_away(session_factory, rounds=1)

    assert before is not None and _recording(session_factory) == before


@pytest.mark.parametrize("steps_before", [0, 3])
def test_a_replay_that_was_away_leaves_the_recorded_outages_as_they_are(
    session_factory: sessionmaker[Session], watch: Watch, steps_before: int
) -> None:
    """Also when the worker starts before the replay does."""
    watch(steps_before)
    _time_passes(session_factory, 8 * 3600)
    _replay_is_away(session_factory, rounds=2)
    watch(LAST_STEP + 1 - steps_before)

    outages = _outages(session_factory)
    (camera,) = outages[AlertCategory.CAMERA_INTERRUPTED]
    (status,) = outages[STATUS]

    # Two losses each, from the last good reading of the recording (test_alerts_replay.py).
    assert [begin.strftime("%H:%M") for begin, _ in camera[0]] == ["17:16", "17:31"]
    assert [begin.strftime("%H:%M") for begin, _ in status[0]] == ["17:21", "17:31"]


def test_an_outage_of_the_demo_printer_without_a_recording_is_on_the_real_clock(
    client: TestClient, session_factory: sessionmaker[Session], watch: Watch
) -> None:
    watch(3)
    _replay_is_away(session_factory, rounds=14)

    (outage,) = incidents_of(session_factory, STATUS)
    assert outage.simulated and utc_now() - outage.started_at < timedelta(hours=1)

    _report_own(session_factory, "Later", utc_now() + timedelta(minutes=1))
    assert _items(client)[0]["title"] == "Later"
