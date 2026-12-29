"""Actionable alerts and the full history snapshot used by the Library and Alerts."""

from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, Severity
from filamentry.core.settings import get_settings
from tests.test_alerts_support import at, signal

pytestmark = pytest.mark.postgres


def test_actionable_alerts_use_server_eligibility(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")
    get_settings.cache_clear()
    try:
        with session_factory.begin() as session:
            for category, key in [
                (AlertCategory.PRINTER_FAILURE, "real failure"),
                (AlertCategory.NEEDS_ATTENTION, "recovered"),
                (AlertCategory.VISUAL_FAILURE, "muted"),
                (AlertCategory.PRINT_FINISHED, "finished"),
            ]:
                alerts.report(session, replace(signal(category, 0, key=key), simulated=False))
            info = signal(AlertCategory.NEEDS_ATTENTION, 0, key="info", title="Info for history")
            alerts.report(session, replace(info, simulated=False, severity=Severity.INFO))
            alerts.report(session, signal(AlertCategory.PRINTER_FAILURE, 0, key="demo failure"))
            alerts.resolve(session, "recovered", at(1))

        muted = client.put(
            "/api/v1/alerts/kinds/possible_problem", json={"muted": True, "version": 0}
        )
        assert muted.status_code == 200

        summary = client.get("/api/v1/alerts/summary").json()
        assert summary["actionable_count"] == 1
        assert summary["new_count"] > summary["actionable_count"]
        assert summary["as_of"]

        top = client.get("/api/v1/alerts", params={"to_look_at": True, "limit": 1}).json()
        assert top["total"] == 1
        assert top["items"][0]["category"] == "printer_failure"
        assert not top["items"][0]["is_demo"]
        assert client.get("/api/v1/alerts").json()["total"] > top["total"]
        history = client.get("/api/v1/inbox").json()
        assert "Info for history" in [row["title"] for row in history["items"]]
    finally:
        get_settings.cache_clear()


def test_mark_all_seen_crosses_the_page_and_leaves_late_arrivals(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    with session_factory.begin() as session:
        for index in range(27):
            alerts.report(session, signal(AlertCategory.PRINTER_FAILURE, 0, key=f"failure:{index}"))

    summary = client.get("/api/v1/alerts/summary").json()
    assert summary["new_count"] == 27
    assert len(client.get("/api/v1/alerts").json()["items"]) == 24

    with session_factory.begin() as session:
        late = alerts.report(session, signal(AlertCategory.PRINTER_FAILURE, 1, key="late arrival"))

    body = {"as_of": summary["as_of"]}
    headers = {"Idempotency-Key": str(uuid4())}
    response = client.post("/api/v1/alerts/seen", json=body, headers=headers)
    assert response.status_code == 200
    marked = response.json()
    assert marked["changed"] == 27
    assert marked["event_id"]

    replay = client.post("/api/v1/alerts/seen", json=body, headers=headers)
    assert replay.status_code == 200
    assert replay.json() == marked

    remaining = client.get("/api/v1/alerts", params={"new_only": True}).json()
    assert [row["id"] for row in remaining["items"]] == [str(late.incident_id)]

    activity = client.get("/api/v1/activity", params={"action": "alerts.all_seen"}).json()
    assert [entry["id"] for entry in activity["items"]] == [marked["event_id"]]
    event_id = marked["event_id"]
    undone = client.post(
        f"/api/v1/activity/{event_id}/undo", headers={"Idempotency-Key": str(uuid4())}
    )
    assert undone.status_code == 200
    assert client.get("/api/v1/alerts/summary").json()["new_count"] == 28
