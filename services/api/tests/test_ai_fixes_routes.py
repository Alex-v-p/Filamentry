"""The AI routes for single decisions, retries and detection, over HTTP."""

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import detection_schedule, runs, service
from filamentry.ai.contracts import RunStatus
from filamentry.ai.models import Run
from filamentry.ai.providers.base import Unreachable
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from tests.test_ai_fakes import FakeLibrary, FakePrinter, run_jobs, use_fake_ai

pytestmark = pytest.mark.postgres

BASE = "/api/v1/ai"
UNKNOWN = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def catalogue(monkeypatch: pytest.MonkeyPatch) -> FakeLibrary:
    library = FakeLibrary()
    library.install(monkeypatch)
    use_fake_ai(monkeypatch)

    return library


def _post(client: TestClient, path: str, body: Any = None, key: str | None = None) -> Any:
    return client.post(
        f"{BASE}{path}", json=body or {}, headers={"Idempotency-Key": key or str(uuid4())}
    )


def _waiting_tag(
    client: TestClient, factory: sessionmaker[Session], model_id: UUID
) -> dict[str, Any]:
    _post(client, "/suggestions", {"model_ids": [str(model_id)]})
    run_jobs(factory, Lane.BACKGROUND)
    item: dict[str, Any] = client.get(f"{BASE}/proposals", params={"status": "pending"}).json()[
        "items"
    ][0]

    return item


def test_one_suggestion_is_accepted_once_and_undone_once(
    client: TestClient, session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    sleeve = catalogue.by_key["sleeve"]
    waiting = _waiting_tag(client, session_factory, sleeve)
    path = f"/proposals/{waiting['id']}"

    accepted = _post(client, f"{path}/accept", key="accept-this-once")
    repeated = _post(client, f"{path}/accept", key="accept-this-once")
    too_late = _post(client, f"{path}/reject")

    assert accepted.json()["status"] == "accepted" and repeated.json() == accepted.json()
    assert too_late.status_code == 409 and too_late.json()["code"] == "already_decided"
    assert catalogue.models[sleeve].tags.count(waiting["value"]["tag"]) == 1

    assert _post(client, f"{path}/undo").json()["status"] == "undone"
    assert _post(client, f"{path}/undo").json()["status"] == "undone"
    assert waiting["value"]["tag"] not in catalogue.models[sleeve].tags


def test_one_suggestion_is_rejected_and_cannot_be_undone(
    client: TestClient, session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    sleeve = catalogue.by_key["sleeve"]
    waiting = _waiting_tag(client, session_factory, sleeve)
    path = f"/proposals/{waiting['id']}"

    rejected = _post(client, f"{path}/reject")
    undone = _post(client, f"{path}/undo")

    assert rejected.json()["status"] == "rejected"
    assert undone.status_code == 409 and undone.json()["code"] == "not_undoable"
    assert waiting["value"]["tag"] not in catalogue.models[sleeve].tags


@pytest.mark.parametrize("verb", ["accept", "reject", "undo"])
def test_an_unknown_suggestion_is_not_found(client: TestClient, verb: str) -> None:
    assert _post(client, f"/proposals/{UNKNOWN}/{verb}").status_code == 404


def test_only_a_run_that_did_not_succeed_is_retried(
    client: TestClient, session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    body = {"model_ids": [str(catalogue.by_key["sleeve"])]}
    run_id = _post(client, "/suggestions", body).json()["runs"][0]["id"]
    path = f"/runs/{run_id}/retry"

    assert _post(client, path).json()["code"] == "not_retryable"

    with unit_of_work(session_factory) as session:
        run = session.get_one(Run, UUID(run_id))
        runs.finish(session, run, RunStatus.FAILED, error=Unreachable("asleep"))

    retried = _post(client, path, key="retry-only-once")
    repeated = _post(client, path, key="retry-only-once")

    assert retried.status_code in (200, 201)
    assert retried.json()["retry_of"] == run_id and retried.json()["status"] == "queued"
    assert repeated.json()["id"] == retried.json()["id"]


def test_the_looks_at_a_running_print_can_be_followed(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake_ai(monkeypatch)
    printer = FakePrinter()
    printer.install(monkeypatch)
    printer.show("clear", utc_now() - timedelta(seconds=1))

    before = client.get(f"{BASE}/detection").json()

    with unit_of_work(session_factory) as session:
        service.controls(session).detection_enabled = True

    detection_schedule.schedule_looks(session_factory)
    run_jobs(session_factory, Lane.DETECTION)

    attempt_id = str(printer.attempt.attempt_id)
    overview = client.get(f"{BASE}/detection").json()
    coverage = client.get(f"{BASE}/detection/attempts/{attempt_id}").json()
    samples = client.get(f"{BASE}/detection/samples", params={"attempt_id": attempt_id}).json()
    picture = client.get(f"{BASE}/detection/samples/{samples['items'][0]['id']}/frame")

    # Nothing was looked at yet: that is "not checked", never "nothing seen".
    assert before["enabled"] is False
    assert before["attempts"][0]["verdict"] == "not_checked"

    assert overview["enabled"] is True and overview["sample"] is True
    assert overview["attempts"][0]["label"] == "Sleeve"
    assert (coverage["verdict"], coverage["checked"], coverage["expected"]) == (
        "nothing_seen",
        1,
        1,
    )
    assert samples["total"] == 1 and samples["items"][0]["simulated"] is True
    assert printer.frame is not None and picture.content == printer.frame.data


def test_an_unknown_picture_is_not_found(client: TestClient) -> None:
    assert client.get(f"{BASE}/detection/samples/{UNKNOWN}/frame").status_code == 404
