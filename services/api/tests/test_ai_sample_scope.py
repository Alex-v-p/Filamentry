"""When the sample AI is there, and that it never gets anything of the owner."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai import jobs as ai_jobs
from filamentry.ai import runs, sample_scope, service
from filamentry.ai.contracts import AiState, Feature, RunStatus
from filamentry.ai.models import DetectionSwitch, Run
from filamentry.ai.providers.base import ChatRequest
from filamentry.ai.providers.sample import NoSampleAnswer, SampleProvider
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ServiceUnavailableError
from filamentry.core.settings import get_settings
from filamentry.library import service as library
from filamentry.library.contracts import NewModel

pytestmark = pytest.mark.postgres

SETTINGS = "/api/v1/ai/settings"

type Factory = sessionmaker[Session]


def _install(patch: pytest.MonkeyPatch, **values: str) -> None:
    for name, value in values.items():
        patch.setenv(f"FILAMENTRY_{name.upper()}", value)

    get_settings.cache_clear()


@pytest.fixture
def demo(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, demo="true")


def _turn(client: TestClient, **values: bool) -> dict[str, object]:
    page = client.get(SETTINGS).json()
    answer = client.put(SETTINGS, json={**page, **values})
    assert answer.status_code == 200, answer.text
    saved: dict[str, object] = answer.json()

    return saved


def _models(factory: Factory) -> tuple[UUID, UUID]:
    """A sample model and one of the owner."""
    with unit_of_work(factory) as session:
        with library.recorded_as_demo(utc_now()):
            sample = library.create_model(session, OWNER, NewModel("NAS drive rail")).model_id

        return sample, library.create_model(session, OWNER, NewModel("My own bracket")).model_id


def test_it_is_only_there_with_demo_data_and_without_a_node(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    without_demo = client.get(SETTINGS).json()
    assert without_demo["has_sample_ai"] is False
    assert without_demo["node"]["state"] == "not_configured"
    refused = client.put(SETTINGS, json={**without_demo, "sample_ai_on": True})
    assert (refused.status_code, refused.json()["code"]) == (409, "no_sample_ai")

    _install(monkeypatch, demo="true")
    fresh = client.get(SETTINGS).json()
    assert (fresh["has_sample_ai"], fresh["sample_ai_on"]) == (True, False)
    _turn(client, sample_ai_on=True)
    assert client.get(SETTINGS).json()["node"]["name"] == "Sample AI"

    _install(
        monkeypatch,
        ai_provider="openai_compatible",
        ai_base_url="http://127.0.0.1:9/v1",
        ai_text_model="llama3",
    )
    with_node = client.get(SETTINGS).json()
    assert (with_node["has_sample_ai"], with_node["sample_ai_on"]) == (False, False)


def test_a_node_ends_it_for_good(
    client: TestClient, session_factory: Factory, demo: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _turn(client, sample_ai_on=True)
    _install(monkeypatch, ai_provider="openai_compatible", ai_base_url="http://127.0.0.1:9/v1")
    ai_jobs.end_sample_ai(session_factory)
    _install(monkeypatch, ai_provider="off")

    assert client.get(SETTINGS).json()["sample_ai_on"] is False


def test_the_test_setting_is_no_node_outside_tests(
    client: TestClient, demo: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, ai_provider="fake", environment="development")

    assert client.get(SETTINGS).json()["node"]["state"] == "not_configured"


def test_own_models_are_refused_when_asked_for_and_when_started(
    client: TestClient, session_factory: Factory, demo: None
) -> None:
    sample_id, own_id = _models(session_factory)
    _turn(client, sample_ai_on=True)

    for request in (
        {"model_ids": [sample_id, own_id]},
        {"model_id": own_id},
        {"request": {"question": "Which version fit?", "model_id": str(own_id)}},
    ):
        with (
            pytest.raises(sample_scope.OnlySampleModelsError) as refused,
            unit_of_work(session_factory) as session,
        ):
            runs.create(session, Feature.TAGS, **{"request": {}, **request})  # type: ignore[arg-type]

        assert refused.value.code == "sample_only"

    with unit_of_work(session_factory) as session:
        run = runs.create(session, Feature.TAGS, request={}, model_ids=[sample_id])
        assert (run.sample, run.model_name) == (True, "Sample AI")


def test_it_never_looks_at_pictures_and_is_off_with_ai(
    client: TestClient, session_factory: Factory, demo: None
) -> None:
    _turn(client, sample_ai_on=True)

    with unit_of_work(session_factory) as session:
        service.controls(session).detection_enabled = True

        with pytest.raises(ServiceUnavailableError) as for_a_print:
            service.provider_for(session, Feature.DETECTION)

        with pytest.raises(ServiceUnavailableError) as for_a_trial:
            service.provider_for_trial(session)

        assert for_a_print.value.code == for_a_trial.value.code == "sample_only"

    _turn(client, ai_on=False)

    with unit_of_work(session_factory) as session, pytest.raises(ServiceUnavailableError):
        service.provider_for(session, Feature.TAGS)


def test_turning_it_off_cancels_its_runs_and_the_demo_takes_them_away(
    client: TestClient, session_factory: Factory, demo: None
) -> None:
    sample_id, _ = _models(session_factory)
    _turn(client, sample_ai_on=True)

    with unit_of_work(session_factory) as session:
        run_id = runs.create(session, Feature.TAGS, request={}, model_ids=[sample_id]).id

    assert _turn(client, sample_ai_on=False)["cancelled_runs"] == 1
    row = client.get(f"/api/v1/ai/runs/{run_id}/details").json()
    assert (row["stop_reason"], row["sample"]) == ("sample_ai_off", True)
    _turn(client, sample_ai_on=True)

    with unit_of_work(session_factory) as session:
        real = Run(
            feature=Feature.TAGS,
            status=RunStatus.SUCCEEDED,
            provider_kind="openai_compatible",
            sample=False,
            request={},
            inputs={},
            correlation_id="of-a-node",
        )
        session.add(real)
        session.add(DetectionSwitch(source="demo", is_on=False, changed_at=utc_now()))
        session.flush()
        assert service.count_demo(session).runs == 1
        service.remove_demo(session)

    with unit_of_work(session_factory) as session:
        assert session.get(Run, run_id) is None
        assert session.get(Run, real.id) is not None
        assert session.get(DetectionSwitch, "demo") is None
        assert service.controls(session).sample_ai_on is False


def test_it_changes_nothing_about_detection_of_the_recording(
    client: TestClient, demo: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, replay_url="http://replay.invalid")

    def detection() -> dict[str, object]:
        parts: list[dict[str, object]] = client.get(SETTINGS).json()["parts"]

        return next(part for part in parts if part["part"] == "detection")

    before = detection()
    assert (before["is_on"], before["blocked_by"]) == (True, None)

    for values in ({"sample_ai_on": True}, {"ai_on": False}, {"sample_ai_on": False}):
        _turn(client, **values)
        assert detection() == before


def test_it_only_has_answers_that_were_prepared() -> None:
    provider = SampleProvider()

    def ask(question: str) -> str:
        request = ChatRequest("ask", "", {"question": question}, {})

        return provider.chat(request, timeout_s=1, checkpoint=lambda: None)

    assert "compare_versions" in ask("Which version fit, and what did I change?")

    with pytest.raises(NoSampleAnswer):
        ask("How do I bake bread?")

    assert provider.health().state is AiState.READY


def test_wires_are_close_to_cables_and_hold_is_not_close_to_hook() -> None:
    wires, cable, hold, hook = SampleProvider().embeddings(
        ["wires", "cable", "hold", "hook"], timeout_s=1, checkpoint=lambda: None
    )

    def closeness(one: list[float], other: list[float]) -> float:
        return sum(a * b for a, b in zip(one, other, strict=True))

    assert closeness(wires, cable) == pytest.approx(1)
    assert closeness(hold, hook) == pytest.approx(0)
