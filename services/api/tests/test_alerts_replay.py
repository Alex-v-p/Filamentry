"""The demo recording's outages: one camera alert and one status alert (I128, I135, H50)."""

from datetime import UTC, datetime, time

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts.contracts import AlertCategory
from filamentry.alerts.models import Incident, Period
from filamentry.printer.models import Printer
from filamentry.printer.observer import Observation
from tests.test_alerts_support import temperatures
from tests.test_printer_support import (
    Others,
    findings_of,
    incidents_of,
    others,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = ["others", "printer_settings", "replay_requests"]

OUTAGES = (AlertCategory.CAMERA_INTERRUPTED, AlertCategory.TELEMETRY_INTERRUPTED)

# (problem began, problem gone) per period, and when the alert closed; recording's clock (UTC).
Snapshot = tuple[list[tuple[time, time | None]], time | None]


def _clock(instant: datetime | None) -> time | None:
    return None if instant is None else instant.astimezone(UTC).time()


def _outages(factory: sessionmaker[Session]) -> dict[str, list[Snapshot]]:
    found: dict[str, list[Snapshot]] = {}

    with factory() as session:
        for category in OUTAGES:
            found[category] = [
                (
                    [
                        (period.started_at.time(), _clock(period.ended_at))
                        for period in session.scalars(
                            select(Period)
                            .where(Period.incident_id == incident.id)
                            .order_by(Period.started_at)
                        )
                    ],
                    _clock(incident.resolved_at),
                )
                for incident in session.scalars(
                    select(Incident).where(Incident.category == category)
                )
            ]

    return found


def test_the_recording_gives_one_camera_and_one_status_alert(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    loop = Observation()
    steps = []

    for _ in range(13):
        loop.run(session_factory)
        steps.append(_outages(session_factory))

    camera = [step[AlertCategory.CAMERA_INTERRUPTED] for step in steps]
    status = [step[AlertCategory.TELEMETRY_INTERRUPTED] for step in steps]

    # Camera: gone at step 4, closed at 6, back at 8 as the same alert.
    assert camera[3] == [] and status[4] == []
    assert len(camera[4]) == 1
    ((first_loss, first_return),), closed = camera[6][0]
    assert first_return is not None and first_loss < first_return and closed is not None
    assert camera[5][0][1] is None and camera[7][0][1] == closed
    assert len(camera[8][0][0]) == 2 and camera[8][0][1] is None

    # Status: gone at step 5, still open at 7, again at 8, closed at 10.
    assert len(status[5]) == 1
    assert status[7][0][0][0][1] is not None and status[7][0][1] is None
    assert len(status[8][0][0]) == 2 and status[8][0][1] is None
    assert status[9][0][1] is None
    assert status[10][0][1] is not None and camera[10][0][1] is not None

    assert [len(steps[12][category]) for category in OUTAGES] == [1, 1]
    assert [len(steps[12][category][0][0]) for category in OUTAGES] == [2, 2]


def test_only_the_drop_at_step_4_of_the_recording_is_a_temperature_alert(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    loop = Observation()

    for _ in range(13):
        loop.run(session_factory)

    (dropped,) = incidents_of(session_factory, AlertCategory.TEMPERATURE)

    assert _clock(dropped.first_observed_at) == time(17, 21)
    assert temperatures(dropped) == {"nozzle_c": 205, "before_c": 235}
    assert findings_of(session_factory, dropped.id) == 1


def test_delivering_the_recording_again_reopens_nothing(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    loop = Observation()

    for _ in range(13):
        loop.run(session_factory)

    before = _outages(session_factory)

    with session_factory.begin() as session:
        for printer in session.scalars(select(Printer)):
            printer.provider_state = {}

    restarted = Observation()

    for _ in range(13):
        restarted.run(session_factory)

    assert _outages(session_factory) == before
