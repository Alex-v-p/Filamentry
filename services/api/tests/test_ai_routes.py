"""The HTTP face: status, versioned controls and idempotent decisions."""

import pytest
from fastapi.testclient import TestClient

from filamentry.core.jobs import Lane
from tests.test_ai_fakes import FakeLibrary, run_jobs, use_fake_ai

pytestmark = pytest.mark.postgres


def test_switched_off_is_reported_and_blocks_suggestions(client: TestClient, monkeypatch) -> None:
    library = FakeLibrary()
    library.install(monkeypatch)

    status = client.get("/api/v1/ai/status").json()
    refused = client.post(
        "/api/v1/ai/suggestions",
        json={"model_ids": [str(library.by_key["sleeve"])]},
        headers={"Idempotency-Key": "suggest-while-off"},
    )

    assert status["state"] == "switched_off"
    assert refused.status_code == 503


def test_controls_keep_two_devices_apart(client: TestClient) -> None:
    read = client.get("/api/v1/ai/controls").json()
    changed = client.put("/api/v1/ai/controls", json={**read, "ask_enabled": False})
    stale = client.put("/api/v1/ai/controls", json={**read, "tags_enabled": False})

    assert changed.json()["version"] == read["version"] + 1
    assert stale.status_code == 409 and stale.json()["code"] == "changed_elsewhere"


def test_bulk_decisions_report_each_one_and_replay_harmlessly(
    client: TestClient, session_factory, monkeypatch
) -> None:
    library = FakeLibrary()
    library.install(monkeypatch)
    use_fake_ai(monkeypatch)
    model_ids = [str(library.by_key[key]) for key in ("sleeve", "rail")]
    queued = client.post(
        "/api/v1/ai/suggestions",
        json={"model_ids": model_ids},
        headers={"Idempotency-Key": "suggest-two"},
    )
    run_jobs(session_factory, Lane.BACKGROUND)
    waiting = client.get("/api/v1/ai/proposals", params={"status": "pending"}).json()["items"]
    body = {
        "decisions": [
            {"proposal_id": waiting[0]["id"], "accept": True},
            {"proposal_id": waiting[1]["id"], "accept": False},
            {"proposal_id": queued.json()["runs"][0]["id"], "accept": True},
        ]
    }
    headers = {"Idempotency-Key": "decide-all-once"}

    first = client.post("/api/v1/ai/proposals/decisions", json=body, headers=headers).json()
    again = client.post("/api/v1/ai/proposals/decisions", json=body, headers=headers).json()

    assert [item["status"] for item in first["results"]] == ["accepted", "rejected", None]
    assert first["results"][2]["error_code"] == "not_found"
    assert again == first
    assert len(library.decisions) == 2
