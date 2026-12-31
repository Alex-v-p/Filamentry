from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal, Severity

pytestmark = pytest.mark.postgres

SEEN_AT = datetime(2026, 1, 15, 17, 31, tzinfo=UTC)


def _strands(step: int) -> AlertSignal:
    return AlertSignal(
        finding_key=f"replay:{step}-camera_fixture-possible_extrusion_failure",
        incident_key="replay:strands-A",
        category=AlertCategory.VISUAL_FAILURE,
        severity=Severity.WARNING,
        title="Possible loose strands",
        detail="Loose strands above the part.",
        observed_at=SEEN_AT + timedelta(seconds=30 * step),
        simulated=True,
    )


def test_two_findings_make_one_incident_even_when_delivered_twice(session: Session) -> None:
    first = alerts.report(session, _strands(6))
    second = alerts.report(session, _strands(7))
    repeated = [alerts.report(session, _strands(step)) for step in (6, 7)]

    assert first.new_incident and first.new_finding
    assert second.new_finding and not second.new_incident
    assert second.incident_id == first.incident_id
    assert not any(result.new_finding or result.new_incident for result in repeated)


def test_a_later_occurrence_opens_a_new_incident_but_a_replay_does_not(session: Session) -> None:
    first = alerts.report(session, _strands(6))
    alerts.resolve(session, "replay:strands-A", SEEN_AT + timedelta(minutes=10))
    replayed = alerts.report(session, _strands(6))

    assert not replayed.new_incident and replayed.incident_id == first.incident_id

    later = alerts.report(session, _strands(40))
    alerts.resolve(session, "replay:strands-A", SEEN_AT + timedelta(minutes=10))
    again = alerts.report(session, _strands(41))

    assert later.new_incident and later.incident_id != first.incident_id
    assert again.incident_id == later.incident_id and not again.new_incident
