"""When the sample AI is there, and that it never gets anything of the owner."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai import jobs as ai_jobs
from filamentry.ai import runs, sample_scope, service
from filamentry.ai.contracts import AiState, Feature, RunStatus, TrialKind, TrialRunState
from filamentry.ai.models import (
    DetectionChange,
    DetectionSwitch,
    Run,
    Trial,
    TrialPicture,
    TrialRun,
)
from filamentry.ai.pictures import PictureOrigin
from filamentry.ai.providers.base import ChatRequest
from filamentry.ai.providers.sample import NoSampleAnswer, SampleProvider
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ServiceUnavailableError
from filamentry.core.jobs import JobRegistry, run_next_job
from filamentry.core.settings import get_settings
from filamentry.library import service as library
from filamentry.library.contracts import Filament, NewModel
from filamentry.planner import service as planner
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.models import Attempt
from tests.demo_loaded import demo_counts_as_loaded
from tests.test_ai_ask_support import load, plain

pytestmark = pytest.mark.postgres

SETTINGS = "/api/v1/ai/settings"

type Factory = sessionmaker[Session]


def _install(patch: pytest.MonkeyPatch, **values: str) -> None:
    for name, value in values.items():
        patch.setenv(f"FILAMENTRY_{name.upper()}", value)

    get_settings.cache_clear()


@pytest.fixture
def demo(monkeypatch: pytest.MonkeyPatch) -> None:
    demo_counts_as_loaded(monkeypatch)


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

    demo_counts_as_loaded(monkeypatch)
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


def _trial(
    session: Session, place: str, *, is_example: bool, made_by_sample_ai: list[bool]
) -> UUID:
    """A trial over a sample picture, with a run for each of ``made_by_sample_ai``."""
    trial = Trial(
        kind=TrialKind.SAMPLE,
        is_example=is_example,
        place=place,
        name="",
        status="finished",
        interval_s=30,
        sensitivity="normal",
        persistence_s=30,
    )
    session.add(trial)
    session.flush()
    session.add(
        TrialPicture(
            trial_id=trial.id,
            position=1,
            origin=PictureOrigin.SAMPLE_SET,
            skipped=False,
            left_out=False,
            media_type="image/png",
            size_bytes=1,
            sha256="synthetic",
            pixel_sha256="synthetic",
        )
    )
    session.add_all(
        TrialRun(trial_id=trial.id, state=TrialRunState.FINISHED, sample=is_sample, done=1, total=1)
        for is_sample in made_by_sample_ai
    )
    session.flush()

    return trial.id


def _left_of(session: Session, trial_id: UUID) -> tuple[int, list[bool]]:
    """Its pictures, and for each run whether the sample AI made it."""
    pictures = session.scalars(select(TrialPicture).where(TrialPicture.trial_id == trial_id)).all()
    trial_runs = session.scalars(select(TrialRun).where(TrialRun.trial_id == trial_id)).all()

    return len(pictures), [run.sample for run in trial_runs]


def test_a_trial_by_the_owners_node_over_sample_pictures_stays(
    session_factory: Factory,
) -> None:
    with unit_of_work(session_factory) as session:
        example = _trial(session, "result", is_example=True, made_by_sample_ai=[True])
        own = _trial(session, "new", is_example=False, made_by_sample_ai=[False])
        assert service.count_demo(session).trials == 1
        service.remove_demo(session)

    with session_factory() as session:
        assert session.get(Trial, example) is None
        assert _left_of(session, example) == (0, [])
        assert session.get(Trial, own) is not None
        assert _left_of(session, own) == (1, [False])


def test_of_an_example_that_the_owners_node_ran_too_only_that_run_stays(
    session_factory: Factory,
) -> None:
    with unit_of_work(session_factory) as session:
        trial_id = _trial(session, "result", is_example=True, made_by_sample_ai=[True, False])
        service.remove_demo(session)

    with session_factory() as session:
        assert session.get_one(Trial, trial_id).is_example is False
        assert _left_of(session, trial_id) == (1, [False])


def test_turning_it_off_from_activity_ends_a_run_that_is_busy(
    client: TestClient, session_factory: Factory, demo: None
) -> None:
    with unit_of_work(session_factory) as session, library.recorded_as_demo(utc_now()):
        models = [
            library.create_model(session, OWNER, NewModel(name)).model_id for name in ("A", "B")
        ]

    _turn(client, sample_ai_on=True)

    with unit_of_work(session_factory) as session:
        run_id = runs.create(session, Feature.TAGS, request={}, model_ids=models).id

    looked_at: list[UUID] = []

    def ask(step: runs.ModelStep) -> runs.SaveReply:
        looked_at.append(step.model_id)

        # As undoing the entry does: only the value.
        with unit_of_work(session_factory) as session:
            service.controls(session, lock=True).sample_ai_on = False

        return lambda session: None

    registry = JobRegistry()
    registry.handler(
        runs.JOB_KIND[Feature.TAGS],
        lambda job, payload: runs.execute_over_models(job, payload, ask),
    )
    run_next_job(session_factory, registry)

    assert looked_at == models[:1]

    with session_factory() as session:
        assert session.get_one(Run, run_id).error_code == runs.StopReason.SAMPLE_AI_OFF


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


def test_all_search_field_examples_answer_with_demo_data(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, ai_provider="off")
    data = load(session_factory, client, monkeypatch)
    _turn(client, sample_ai_on=True)

    for question, outcome in (
        ("Which revision of Split Ethernet sleeve fits?", "answer"),
        ("What did I print last?", "answer"),
        ("What can I print with less than 50 g?", "filters"),
        ("What can I print with less than 50 g of Black PETG?", "filters"),
        ("Why can’t I fit this job?", "answer"),
    ):
        answer = data.ask(question)
        assert answer["sample"] is True
        assert answer["outcome"] == outcome, (question, answer)

        if question.startswith("Which revision"):
            assert plain(answer["answer"]["title"]) == "Revision b fit"
        if outcome == "filters":
            assert {"name": "maxg", "values": ["50"]} in answer["filters"]["filters"]

    with unit_of_work(session_factory) as session:
        planner.remove_sample_plan(session)

    without_plan = data.ask("Why can’t I fit this job?")
    assert plain(without_plan["answer"]["title"]) == "There’s no accepted sample plan"

    unanswered = data.ask("How do I bake bread?")
    latest = client.get("/api/v1/ai/latest-runs").json()
    run = next(one for one in latest["recent"] if one["id"] == unanswered["run_id"])
    assert unanswered["outcome"] == run["stop_reason"] == "no_sample_answer"


def test_the_50_gram_example_uses_the_whole_known_filament_pair(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, ai_provider="off")
    data = load(session_factory, client, monkeypatch)
    with unit_of_work(session_factory) as session, library.recorded_as_demo(utc_now()):
        for name, filament in (
            ("Silk clip", Filament("PLA Silk", "Black")),
            ("Other clip", Filament("PETG", "Black PLA")),
            ("Silk hook", Filament("Silk", "White")),
        ):
            model = library.create_model(session, OWNER, NewModel(name))
            library.set_part_filaments(session, OWNER, model.part_id, [filament])

    _turn(client, sample_ai_on=True)
    answer = data.ask("What can I print with less than 50 g of Black PLA Silk?")

    assert answer["outcome"] == "filters"
    assert {one["name"]: one["values"] for one in answer["filters"]["filters"]} == {
        "maxg": ["50"],
        "colour": ["Black"],
        "material": ["PLA Silk"],
    }


def test_a_subjectless_fit_example_uses_the_sample_plan(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, ai_provider="off")
    data = load(session_factory, client, monkeypatch)
    with unit_of_work(session_factory) as session:
        assert planner.count_plans(session).has_sample_plan
        model = library.create_model(session, OWNER, NewModel("My last opened model"))
        library.mark_opened(session, model.model_id)

    _turn(client, sample_ai_on=True)
    answer = data.ask("Why can’t I fit this job?")

    assert answer["outcome"] == "answer"
    assert answer["subject"]["id"] == str(data.model("NAS enclosure"))


def test_archiving_the_last_printed_model_keeps_its_sample_print_in_the_answer(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, ai_provider="off")
    data = load(session_factory, client, monkeypatch)
    _turn(client, sample_ai_on=True)
    sleeve_id = data.model("Split Ethernet sleeve")

    before = data.ask("What did I print last?")
    assert before["subject"]["id"] == str(sleeve_id)

    with unit_of_work(session_factory) as session:
        library.set_archived(session, OWNER, sleeve_id, archived=True)

    after = data.ask("What did I print last?")
    assert after["subject"] == before["subject"]


def test_wires_are_close_to_cables_and_hold_is_not_close_to_hook() -> None:
    wires, cable, hold, hook = SampleProvider().embeddings(
        ["wires", "cable", "hold", "hook"], timeout_s=1, checkpoint=lambda: None
    )

    def closeness(one: list[float], other: list[float]) -> float:
        return sum(a * b for a, b in zip(one, other, strict=True))

    assert closeness(wires, cable) == pytest.approx(1)
    assert closeness(hold, hook) == pytest.approx(0)


def test_the_prints_of_the_recording_go_with_what_was_noted_about_them(
    session_factory: Factory,
) -> None:
    def note(session: Session, *, simulated: bool, stopped_by: str | None = None) -> UUID:
        attempt = Attempt(
            origin=AttemptOrigin.OBSERVED, state=AttemptState.SUCCEEDED, simulated=simulated
        )
        session.add(attempt)
        session.flush()
        session.add(DetectionChange(attempt_id=attempt.id, at=utc_now(), stopped_by=stopped_by))

        return attempt.id

    with unit_of_work(session_factory) as session:
        note(session, simulated=True)
        note(session, simulated=True, stopped_by="detection_off")
        own = note(session, simulated=False)

        assert service.count_demo(session).checked_prints == 1
        service.remove_demo(session)

    with session_factory() as session:
        assert session.scalars(select(DetectionChange.attempt_id)).all() == [own]
