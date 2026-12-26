"""The HTTP face: status, versioned controls and idempotent decisions."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts.models import Incident
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from filamentry.core.settings import get_settings
from tests.test_ai_fakes import FakeLibrary, run_jobs, use_fake_ai

pytestmark = pytest.mark.postgres


def test_switched_off_is_reported_and_blocks_suggestions(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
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


def test_a_trial_over_http_leaves_no_incident_and_touches_no_attempt(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    use_fake_ai(monkeypatch)
    monkeypatch.setenv("FILAMENTRY_CACHE_DIR", str(tmp_path))
    get_settings.cache_clear()
    created = client.post(
        "/api/v1/ai/trials",
        json={"name": "Synthetic"},
        headers={"Idempotency-Key": "create-trial-once"},
    ).json()
    frames_url = f"/api/v1/ai/uploads/trials/{created['id']}/frames"

    for offset_s in (0, 30):
        client.post(
            frames_url,
            data={"offset_s": str(offset_s), "expected": "loose_strands"},
            files={"file": ("frame.svg", b'<svg data-scene="loose_strands"></svg>')},
        )

    client.post(f"/api/v1/ai/trials/{created['id']}/run")
    run_jobs(session_factory, Lane.BACKGROUND)
    finished = client.get(f"/api/v1/ai/trials/{created['id']}").json()

    assert finished["status"] == "finished" and finished["frame_count"] == 2
    assert finished["result"]["missed_frames"] == 0

    # Attempts, stock and reservations belong to other modules; a trial has no table of theirs.
    with unit_of_work(session_factory) as session:
        assert session.execute(select(func.count()).select_from(Incident)).scalar_one() == 0


def test_values_beyond_their_limits_are_refused(client: TestClient) -> None:
    controls = client.get("/api/v1/ai/controls").json()

    too_long_expiry = client.put(
        "/api/v1/ai/controls", json={**controls, "background_expiry_s": 2**31}
    )
    too_long_filter = client.post(
        "/api/v1/ai/ask/filters", json={"library_filter": {"text": "x" * 501}}
    )
    too_far_frame = client.post(
        "/api/v1/ai/uploads/trials/00000000-0000-0000-0000-000000000000/frames",
        data={"offset_s": str(2**31)},
        files={"file": ("frame.svg", b"<svg></svg>")},
    )

    assert too_long_expiry.status_code == 422
    assert too_long_filter.status_code == 422
    assert too_far_frame.status_code == 422
