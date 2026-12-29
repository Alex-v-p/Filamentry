"""The HTTP face: status, versioned controls and idempotent decisions."""

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import detection_state, node_test, runs, service
from filamentry.ai import jobs as ai_jobs
from filamentry.ai.contracts import Feature
from filamentry.ai.providers.openai_compatible import OpenAiCompatibleProvider
from filamentry.alerts.models import Incident
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.idempotency import IdempotencyRecord
from filamentry.core.jobs import JobRegistry, Lane
from filamentry.core.settings import Settings, get_settings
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
    too_far_frame = client.post(
        "/api/v1/ai/uploads/trials/00000000-0000-0000-0000-000000000000/frames",
        data={"offset_s": str(2**31)},
        files={"file": ("frame.svg", b"<svg></svg>")},
    )

    assert too_long_expiry.status_code == 422
    assert too_far_frame.status_code == 422


# ── AI settings, the node and its test ──────────────────────────────────────────────────────────
SETTINGS = "/api/v1/ai/settings"


def _set_up_node(patch: pytest.MonkeyPatch, **models: str) -> None:
    patch.setenv("FILAMENTRY_AI_PROVIDER", "openai_compatible")
    patch.setenv("FILAMENTRY_AI_BASE_URL", "http://127.0.0.1:9/v1")

    for name, model in {"text": "llama3", **models}.items():
        patch.setenv(f"FILAMENTRY_AI_{name.upper()}_MODEL", model)

    get_settings.cache_clear()


def test_old_drop_time_is_read_and_does_not_block_another_switch(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake_ai(monkeypatch)
    with unit_of_work(session_factory) as session:
        service.controls(session).background_expiry_s = 900

    opened = client.get(SETTINGS)
    assert opened.status_code == 200 and opened.json()["background_expiry_s"] == 900

    saved = client.put(SETTINGS, json={**opened.json(), "answers_on": False})
    assert saved.status_code == 200
    settings = saved.json()["settings"]
    assert (settings["answers_on"], settings["background_expiry_s"]) == (False, 900)

    invalid = client.put(SETTINGS, json={**settings, "background_expiry_s": 1800})
    assert invalid.status_code == 422
    assert client.get(SETTINGS).json()["background_expiry_s"] == 900


def test_ai_is_off_in_settings_when_neither_provider_is_set_up(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FILAMENTRY_AI_PROVIDER", "off")
    get_settings.cache_clear()
    with unit_of_work(session_factory) as session:
        row = service.controls(session)
        row.enabled = True
        row.sample_ai_on = False

    settings = client.get(SETTINGS).json()
    assert (settings["ai_on"], settings["node"]["state"]) == (False, "not_configured")
    assert settings["ai_saved_on"] is True
    saved = client.put(SETTINGS, json={**settings, "answers_on": False})
    assert saved.status_code == 200 and saved.json()["settings"]["ai_on"] is False
    assert saved.json()["settings"]["ai_saved_on"] is True
    with session_factory() as session:
        assert service.controls(session).enabled


def test_two_tabs_retry_the_same_question_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake_ai(monkeypatch)
    url = "/api/v1/ai/questions"
    body = {"question": "Which version fit?"}
    first = client.post(url, json=body)
    assert first.status_code == 200
    run_id = first.json()["run_id"]
    assert client.post(f"{url}/{run_id}/cancel").status_code == 200
    ready = threading.Barrier(2)

    def try_again(key: str) -> str:
        proposed_context = (
            None
            if key == "first-tab"
            else {"kind": "model", "id": "46d4a591-1767-496d-a8d2-798157ab519d"}
        )
        ready.wait(timeout=10)
        answer = client.post(
            url,
            json={**body, "subject": proposed_context, "replaces_run_id": run_id},
            headers={"Idempotency-Key": key},
        )
        assert answer.status_code == 200
        replacement: str = answer.json()["run_id"]

        return replacement

    with ThreadPoolExecutor(max_workers=2) as tabs:
        first_tab, second_tab = list(tabs.map(try_again, ["first-tab", "second-tab"]))

    assert first_tab == second_tab != run_id
    assert client.post(f"/api/v1/ai/runs/{run_id}/retry").json()["id"] == first_tab
    assert client.get("/api/v1/ai/latest-runs").json()["waiting_total"] == 1


def test_retry_again_after_the_first_replacement_finishes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake_ai(monkeypatch)
    first = client.post("/api/v1/ai/questions", json={"question": "Which version fit?"}).json()
    base = f"/api/v1/ai/runs/{first['run_id']}"
    assert client.post(f"{base}/cancel").status_code == 200

    headers = {"Idempotency-Key": "first-try"}
    replacement = client.post(f"{base}/retry", headers=headers).json()["id"]
    assert client.post(f"/api/v1/ai/runs/{replacement}/cancel").status_code == 200

    replay = client.post(f"{base}/retry", headers=headers)
    retry = client.post(f"{base}/retry")
    assert (replay.status_code, replay.json()["id"]) == (200, replacement)
    assert retry.status_code == 200 and retry.json()["id"] != replacement
    assert retry.json()["status"] == "queued"


def _answer_with(
    patch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]
) -> list[str]:
    """Every request of the node's provider ends here. Returns the paths that were asked."""
    asked: list[str] = []
    create = OpenAiCompatibleProvider.__init__

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)

        return handler(request)

    def with_transport(self: OpenAiCompatibleProvider, settings: Settings) -> None:
        create(self, settings, httpx.MockTransport(answer))

    patch.setattr(OpenAiCompatibleProvider, "__init__", with_transport)

    return asked


def _working_node(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/models"):
        return httpx.Response(200, json={"data": [{"id": "llama3"}]})

    if request.url.path.endswith("/embeddings"):
        vectors = [{"index": index, "embedding": [1.0, 0.0]} for index in range(2)]

        return httpx.Response(200, json={"data": vectors})

    # The model for pictures gives nonsense.
    is_text = b'"model":"llama3"' in request.content.replace(b": ", b":")
    content = '{"ok": true}' if is_text else "nonsense"

    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def _outcomes(test: dict[str, Any]) -> dict[str, str]:
    return {step["step"]: step["outcome"] for step in test["steps"]}


def _blocks(page: dict[str, Any]) -> dict[str, str | None]:
    return {part["part"]: part["blocked_by"] for part in page["parts"]}


def test_a_step_that_fails_blocks_only_what_needs_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_up_node(monkeypatch, vision="look", embedding="embed")
    _answer_with(monkeypatch, _working_node)

    tested = client.post("/api/v1/ai/test").json()
    page = client.get(SETTINGS).json()

    assert _outcomes(tested) == {
        "address": "passed",
        "text": "passed",
        "pictures": "failed",
        "meaning": "passed",
    }
    assert page["node"]["test"] == tested
    assert _blocks(page) == {
        "answers": None,
        "tags": None,
        "descriptions": None,
        "meaning": None,
        "detection": "test_failed",
    }
    assert "127.0.0.1" not in client.get(SETTINGS).text


def test_a_step_that_failed_stays_so_until_a_later_test_passes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, session_factory: sessionmaker[Session]
) -> None:
    is_asleep = False

    def node(request: httpx.Request) -> httpx.Response:
        if is_asleep:
            raise httpx.ConnectError("refused", request=request)

        return _working_node(request)

    def stopped_by() -> str | None:
        with session_factory() as session:
            return detection_state.model_stopped_by(session)

    _set_up_node(monkeypatch, vision="look", embedding="embed")
    _answer_with(monkeypatch, node)
    client.post("/api/v1/ai/test")
    assert stopped_by() == "no_picture_model"

    # The node sleeps: nothing new is known about its pictures.
    is_asleep = True
    tested = client.post("/api/v1/ai/test").json()
    assert _outcomes(tested)["pictures"] == "not_run"
    assert stopped_by() == "no_picture_model"

    with session_factory.begin() as session:
        service.store_test(session, [{"step": "pictures", "outcome": "passed"}], utc_now())

    assert stopped_by() is None


def test_a_picture_step_without_an_answer_leaves_detection_as_it_was(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, session_factory: sessionmaker[Session]
) -> None:
    """The model is still being loaded after a restart, which says nothing about its pictures."""
    answers: list[Exception | str] = []

    def node(request: httpx.Request) -> httpx.Response:
        is_picture = b'"model":"look"' in request.content.replace(b": ", b":")

        if not is_picture:
            return _working_node(request)

        answer = answers.pop(0)

        if isinstance(answer, Exception):
            raise answer

        return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

    def test_with(*wanted: Exception | str) -> tuple[str, str | None]:
        answers[:] = wanted
        tested = client.post("/api/v1/ai/test").json()

        with session_factory() as session:
            return _outcomes(tested)["pictures"], detection_state.model_stopped_by(session)

    _set_up_node(monkeypatch, vision="look")
    _answer_with(monkeypatch, node)

    assert test_with(httpx.ReadTimeout("slow")) == ("failed", None)
    assert _blocks(client.get(SETTINGS).json())["detection"] is None
    assert test_with(httpx.ConnectError("refused")) == ("failed", None)

    # It couldn't read the picture, also when asked once more. A later silence takes nothing back.
    assert test_with("nonsense", "nonsense") == ("failed", "no_picture_model")
    assert test_with(httpx.ReadTimeout("slow")) == ("failed", "no_picture_model")
    assert test_with('{"ok": true}') == ("passed", None)


def test_a_node_that_does_not_answer_runs_no_other_step(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    _set_up_node(monkeypatch)
    asked = _answer_with(monkeypatch, refuse)

    tested = client.post("/api/v1/ai/test").json()

    assert tested["steps"][0]["reason"] == "ai_unreachable"
    assert _outcomes(tested) == {
        "address": "failed",
        "text": "not_run",
        "pictures": "not_set_up",
        "meaning": "not_set_up",
    }
    assert len(asked) == 1
    node = client.get(SETTINGS).json()["node"]
    assert node["state"] == "unreachable" and node["state_since"] is not None


def test_a_test_ends_in_time_however_slow_the_node_is(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    released = threading.Event()

    def slow(request: httpx.Request) -> httpx.Response:
        if not request.url.path.endswith("/models"):
            released.wait(10)

        return _working_node(request)

    monkeypatch.setattr(node_test, "TOTAL_S", 0.3)
    _set_up_node(monkeypatch, embedding="embed")
    _answer_with(monkeypatch, slow)
    began_at = time.monotonic()

    tested = client.post("/api/v1/ai/test").json()

    assert time.monotonic() - began_at < 5
    released.set()
    assert tested["steps"][1]["reason"] == "ai_timed_out"
    assert _outcomes(tested)["meaning"] == "not_run"


def test_with_ai_off_no_request_leaves_at_all(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_up_node(monkeypatch, vision="look", embedding="embed")
    asked = _answer_with(monkeypatch, _working_node)
    page = client.get(SETTINGS).json()
    saved = client.put(SETTINGS, json={**page, "ai_on": False}).json()

    assert saved["settings"]["node"]["state"] == "switched_off"
    assert saved["event_id"] is not None

    refused = client.post("/api/v1/ai/test")
    assert (refused.status_code, refused.json()["code"]) == (503, "ai_switched_off")
    assert client.post("/api/v1/ai/status/check").json()["state"] == "switched_off"
    question = client.post("/api/v1/ai/questions", json={"question": "Which version fit?"})
    assert (question.status_code, question.json()["code"]) == (503, "ai_switched_off")
    client.get("/api/v1/ai/latest-runs")

    registry = JobRegistry()
    ai_jobs.register(registry)

    for loop in registry.loops:
        loop.run(session_factory)

    assert asked == []

    # On again: the check asks the address, and the test runs by itself.
    client.put(SETTINGS, json={**saved["settings"], "ai_on": True})
    ai_jobs.watch_health(session_factory)
    assert asked == ["/v1/models"]

    for _ in range(2):
        next(loop for loop in registry.loops if loop.name == "ai.test").run(session_factory)

    assert asked.count("/v1/embeddings") == 1
    assert client.get(SETTINGS).json()["node"]["test"] is not None


def test_settings_keep_their_limits_and_replay_harmlessly(client: TestClient) -> None:
    page = client.get(SETTINGS).json()
    headers = {"Idempotency-Key": "save-settings-once"}

    too_long = client.put(SETTINGS, json={**page, "run_timeout_s": 300})
    first = client.put(SETTINGS, json={**page, "queue_limit": 60}, headers=headers)
    again = client.put(SETTINGS, json={**page, "queue_limit": 60}, headers=headers)
    stale = client.put(SETTINGS, json={**page, "queue_limit": 70})

    assert too_long.status_code == 422
    assert first.status_code == 200 and again.json() == first.json()
    assert first.json()["settings"]["version"] == page["version"] + 1
    assert stale.json()["code"] == "changed_elsewhere"


def test_a_cancelled_run_is_put_back_over_http(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    library = FakeLibrary()
    library.install(monkeypatch)
    use_fake_ai(monkeypatch)
    body = {"model_ids": [str(library.by_key["sleeve"])]}
    run_id = client.post("/api/v1/ai/suggestions", json=body).json()["runs"][0]["id"]

    client.post(f"/api/v1/ai/runs/{run_id}/cancel")
    cancelled = client.get("/api/v1/ai/latest-runs").json()["recent"][0]
    put_back = client.post("/api/v1/ai/runs/put-back", json={"run_ids": [run_id]}).json()
    waiting = client.get("/api/v1/ai/latest-runs").json()["waiting"][0]
    nothing_left = client.post(f"/api/v1/ai/runs/{run_id}/continue").json()

    assert (cancelled["stop_reason"], cancelled["button"]) == ("cancelled", "try_again")
    assert put_back == {"put_back": 1}
    assert (waiting["id"], waiting["place"], waiting["button"]) == (run_id, 1, "cancel")
    assert nothing_left["code"] == "run_not_finished"
    run_jobs(session_factory, Lane.BACKGROUND)
    done = client.get(f"/api/v1/ai/runs/{run_id}/details").json()
    assert (done["status"], done["result"], done["came_of_it"]) == (
        "succeeded",
        "tags",
        "not_decided",
    )


@pytest.mark.parametrize("switch", ["tags_on", "ai_on"])
def test_undo_after_turning_something_off_puts_back_exactly_those_runs(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    switch: str,
) -> None:
    use_fake_ai(monkeypatch)

    # More than the 20 that the list of latest runs shows.
    with unit_of_work(session_factory) as session:
        run_ids = [str(runs.create(session, Feature.TAGS, request={}).id) for _ in range(25)]

    client.post(f"/api/v1/ai/runs/{run_ids.pop(0)}/cancel")
    page = client.get(SETTINGS).json()

    off = client.put(SETTINGS, json={**page, switch: False}).json()
    assert off["cancelled_runs"] == 24
    assert off["cancelled_run_ids"] == run_ids

    event_id = off["event_id"]
    assert client.post(f"/api/v1/activity/{event_id}/undo").status_code == 200
    assert client.get(SETTINGS).json()[switch] is True
    waiting = client.get("/api/v1/ai/latest-runs", params={"all_waiting": True}).json()["waiting"]
    assert [row["id"] for row in waiting] == run_ids


def test_no_save_about_a_question_stores_its_text(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stored results of saves are never deleted, and a question is kept for 30 days only."""
    use_fake_ai(monkeypatch)
    marker = "secret-marker-question"

    with unit_of_work(session_factory) as session:
        request = {"question": marker, "model_id": None}
        run_id = runs.create(session, Feature.ASK, request=request).id

    base = f"/api/v1/ai/runs/{run_id}"
    saves = [
        client.post(f"{base}/cancel"),
        client.post("/api/v1/ai/runs/put-back", json={"run_ids": [str(run_id)]}),
        client.post(f"{base}/cancel"),
        client.post(f"{base}/retry"),
    ]

    assert [save.status_code for save in saves] == [200] * 4

    with session_factory() as session:
        stored = [record.result for record in session.scalars(select(IdempotencyRecord))]

    assert len(stored) == 4
    assert marker not in repr(stored)
