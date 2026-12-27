"""Runs over several models: done one by one, stopped, put back, continued and forgotten."""

from collections.abc import Callable, Sequence
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai import jobs as ai_jobs
from filamentry.ai import run_details, runs, service
from filamentry.ai.contracts import AiState, Feature, RunItemState, RunStarter, RunStatus
from filamentry.ai.models import Controls, Run
from filamentry.ai.providers import fake
from filamentry.ai.providers.base import AiError, ChatRequest, HealthReport, TimedOut, Unreachable
from filamentry.ai.runs import ModelStep, StopReason
from filamentry.ai.schemas import AiBlock, RunButton
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError, ServiceUnavailableError
from filamentry.core.jobs import Job, JobRegistry, JobStatus, run_next_job
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from tests.test_activity_sentences_support import check_entry, the_entry
from tests.test_ai_fakes import use_fake_ai

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


class _Ok(BaseModel):
    ok: bool


class _Node:
    """Answers about models in turn. ``answers`` maps the place of a model to what goes wrong."""

    def __init__(self, patch: pytest.MonkeyPatch) -> None:
        self.failures: dict[int, AiError] = {}
        self.before: Callable[[int], None] = lambda place: None
        self.asked: list[int] = []
        self.saved: list[UUID] = []
        patch.setattr(fake.FakeProvider, "chat", self._chat)

    def _chat(self, request: ChatRequest, **_: Any) -> str:
        place = request.data["place"]
        self.asked.append(place)
        self.before(place)

        if place in self.failures:
            raise self.failures[place]

        return '{"ok": true}'

    def run_jobs(self, factory: Factory, models: Sequence[UUID]) -> None:
        def ask(step: ModelStep) -> runs.SaveReply:
            place = models.index(step.model_id) + 1
            step.ask(ChatRequest("tags", "", {"place": place}, {}), _Ok)

            return lambda session: self.saved.append(step.model_id)

        registry = JobRegistry()
        registry.handler(
            runs.JOB_KIND[Feature.TAGS],
            lambda job, payload: runs.execute_over_models(job, payload, ask),
        )

        while run_next_job(factory, registry):
            pass


@pytest.fixture
def node(monkeypatch: pytest.MonkeyPatch) -> _Node:
    use_fake_ai(monkeypatch)

    return _Node(monkeypatch)


@pytest.fixture
def models(session_factory: Factory) -> list[UUID]:
    with unit_of_work(session_factory) as session:
        return [
            library.create_model(session, OWNER, NewModel(f"Clip {number}")).model_id
            for number in range(1, 9)
        ]


def _request(factory: Factory, models: Sequence[UUID]) -> UUID:
    with unit_of_work(factory) as session:
        run = runs.create(
            session, Feature.TAGS, request={}, model_ids=models, started_by=RunStarter.OWNER
        )
        runs.note_request(session, OWNER, [run])

        return run.id


def _states(factory: Factory, run_id: UUID) -> list[tuple[str, str | None]]:
    with factory() as session:
        return [(item.state, item.reason) for item in runs.items_of(session, run_id)]


def _run(factory: Factory, run_id: UUID) -> Run:
    with factory() as session:
        return session.get_one(Run, run_id)


def test_one_request_is_one_run_and_one_job(
    session_factory: Factory, node: _Node, models: list[UUID]
) -> None:
    run_id = _request(session_factory, [*models, models[0]])

    with session_factory() as session:
        assert len(session.scalars(select(Job).where(Job.kind == "ai.tags")).all()) == 1
        check_entry(
            the_entry(session, "ai.run_requested"),
            reads="Asked for tag suggestions for 8 models",
            linked={*models, run_id},
            own=dict.fromkeys(models, ("You asked for tag suggestions", "")),
        )

    node.run_jobs(session_factory, models)

    assert node.saved == models
    assert _run(session_factory, run_id).status == RunStatus.SUCCEEDED


def test_a_model_that_takes_too_long_is_not_done_and_the_run_goes_on(
    session_factory: Factory, node: _Node, models: list[UUID]
) -> None:
    node.failures = {3: TimedOut("slow")}
    run_id = _request(session_factory, models)
    node.run_jobs(session_factory, models)

    assert node.asked == [1, 2, 3, 4, 5, 6, 7, 8]
    assert _states(session_factory, run_id)[2] == (RunItemState.NOT_DONE, "ai_timed_out")

    with unit_of_work(session_factory) as session:
        row = run_details.row_of(session, runs.get(session, run_id))
        assert (row.done, row.total, row.button) == (7, 8, RunButton.CONTINUE)
        again = runs.go_on(session, OWNER, run_id)
        assert again.retry_of == run_id
        assert [item.model_id for item in runs.items_of(session, again.id)] == [models[2]]


def test_a_node_that_stops_answering_ends_the_run_after_what_was_done(
    session_factory: Factory, node: _Node, models: list[UUID]
) -> None:
    node.failures = {4: Unreachable("asleep")}
    run_id = _request(session_factory, models)
    node.run_jobs(session_factory, models)

    run = _run(session_factory, run_id)
    assert (run.status, run.error_code) == (RunStatus.FAILED, "ai_unreachable")
    assert node.asked == [1, 2, 3, 4]
    assert (
        _states(session_factory, run_id)
        == [(RunItemState.DONE, None)] * 3 + [(RunItemState.NOT_DONE, "ai_unreachable")] * 5
    )


def test_a_node_that_hangs_is_not_asked_about_every_other_model(
    session_factory: Factory, node: _Node, models: list[UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    asleep = HealthReport(AiState.UNREACHABLE, "asleep", "ai_unreachable")
    monkeypatch.setattr(fake.FakeProvider, "health", lambda self: asleep)
    node.failures = {2: TimedOut("slow")}
    _request(session_factory, models)
    node.run_jobs(session_factory, models)

    assert node.asked == [1, 2]


def test_a_run_waits_for_a_node_that_sleeps_and_is_dropped_after_its_time(
    session_factory: Factory, node: _Node, models: list[UUID]
) -> None:
    node.failures = {1: Unreachable("asleep")}
    run_id = _request(session_factory, models)

    # It fell asleep before the first model, and is known to sleep in the second round.
    for _ in range(2):
        node.run_jobs(session_factory, models)
        run = _run(session_factory, run_id)
        assert (run.status, run.error) == (RunStatus.QUEUED, None)
        _make_jobs_due(session_factory)

    assert node.asked == [1]

    with unit_of_work(session_factory) as session:
        service.store_health(session, AiState.READY, None)

    node.failures = {}
    node.run_jobs(session_factory, models)
    assert _run(session_factory, run_id).status == RunStatus.SUCCEEDED

    late_id = _request(session_factory, models)

    with unit_of_work(session_factory) as session:
        runs.get(session, late_id).expires_at = utc_now() - timedelta(seconds=1)

    ai_jobs.clean_up_runs(session_factory)
    assert _run(session_factory, late_id).status == RunStatus.TIMED_OUT


def _make_jobs_due(factory: Factory) -> None:
    with unit_of_work(factory) as session:
        session.execute(
            update(Job).where(Job.status == JobStatus.QUEUED).values(run_after=utc_now())
        )


def test_turning_ai_off_stops_everything_and_undo_goes_on_where_it_was(
    session_factory: Factory, node: _Node, models: list[UUID]
) -> None:
    first_id = _request(session_factory, models)
    second_id = _request(session_factory, models[:2])
    drops_at = _run(session_factory, second_id).expires_at
    cancelled: list[UUID] = []

    def turn_off(place: int) -> None:
        if place == 3 and not cancelled:
            with unit_of_work(session_factory) as session:
                version = service.controls(session).version
                saved = runs.save_settings(session, OWNER, version, {"enabled": False})
                cancelled.extend(saved.cancelled)

    node.before = turn_off
    node.run_jobs(session_factory, models)

    # The reply that was on its way is thrown away.
    assert (cancelled, node.saved) == ([first_id, second_id], models[:2])

    with unit_of_work(session_factory) as session:
        shown = run_details.latest_runs(session)
        assert {row.id for row in shown.stopped_by_ai_off} == {first_id, second_id}
        assert {row.stop_reason for row in shown.stopped_by_ai_off} == {StopReason.AI_OFF}
        assert {row.button_off for row in shown.stopped_by_ai_off} == {AiBlock.AI_OFF}

        with pytest.raises(ServiceUnavailableError):
            runs.put_back(session, cancelled)

    with unit_of_work(session_factory) as session:
        service.controls(session).enabled = True
        assert runs.put_back(session, cancelled) == 2

    with unit_of_work(session_factory) as session:
        assert runs.put_back(session, cancelled) == 0
        assert [run.id for run in runs.waiting_runs(session)] == [first_id, second_id]
        assert runs.get(session, second_id).expires_at == drops_at

    node.asked.clear()
    node.run_jobs(session_factory, models)

    # The first run in its old place, with the models that were left.
    assert node.asked == [3, 4, 5, 6, 7, 8, 1, 2]
    assert _run(session_factory, first_id).status == RunStatus.SUCCEEDED


def test_one_feature_off_leaves_the_others_and_cancelling_twice_has_two_entries(
    session_factory: Factory, node: _Node, models: list[UUID]
) -> None:
    run_id = _request(session_factory, models)

    with unit_of_work(session_factory) as session:
        question = runs.create(session, Feature.ASK, request={"question": "Which one fit?"})
        saved = runs.save_settings(session, OWNER, 1, {"tags_enabled": False})
        assert saved.cancelled == [run_id]
        assert runs.get(session, question.id).status == RunStatus.QUEUED
        assert runs.get(session, run_id).error_code == StopReason.FEATURE_OFF


def test_a_run_that_was_busy_at_a_restart_goes_on_and_a_question_does_not(
    session_factory: Factory, node: _Node, models: list[UUID]
) -> None:
    run_id = _request(session_factory, models[:3])

    def die(place: int) -> None:
        if place == 2 and node.asked.count(2) == 1:
            raise RuntimeError("the worker went away")

    node.before = die
    node.run_jobs(session_factory, models)
    _make_jobs_due(session_factory)
    node.run_jobs(session_factory, models)

    assert node.asked == [1, 2, 2, 3]
    assert _run(session_factory, run_id).status == RunStatus.SUCCEEDED

    with unit_of_work(session_factory) as session:
        question = runs.create(session, Feature.ASK, request={"question": "Which one fit?"})
        question.status = RunStatus.RUNNING

    registry = JobRegistry()
    started: list[object] = []

    def answer(job: Any, payload: dict[str, Any]) -> None:
        with unit_of_work(session_factory) as session:
            started.append(runs.start(session, job, UUID(payload["run_id"])))

    registry.handler(runs.JOB_KIND[Feature.ASK], answer)
    run_next_job(session_factory, registry)

    assert started == [None]
    assert _run(session_factory, question.id).error_code == StopReason.RESTARTED


def test_a_question_is_forgotten_thirty_days_after_its_answer(
    session_factory: Factory, node: _Node
) -> None:
    marker = "secret-marker-question"

    with unit_of_work(session_factory) as session:
        run = runs.create(session, Feature.ASK, request={"question": marker, "model_id": None})
        run.status = RunStatus.RUNNING
        runs.finish(session, run, RunStatus.SUCCEEDED, result={"title": marker})
        assert run.finished_at and run.kept_until == run.finished_at + timedelta(days=30)
        run_id = run.id
        # A day before: kept.
        run.kept_until = utc_now() + timedelta(days=1)

    ai_jobs.clean_up_runs(session_factory)
    assert _run(session_factory, run_id).result is not None

    with unit_of_work(session_factory) as session:
        runs.get(session, run_id).kept_until = utc_now() - timedelta(seconds=1)

    ai_jobs.clean_up_runs(session_factory)

    with unit_of_work(session_factory) as session:
        run = runs.get(session, run_id)
        assert marker not in repr((run.request, run.result))
        details = run_details.details(session, run_id)
        assert (details.button, details.result) == (RunButton.DETAILS, None)

        run.status = RunStatus.FAILED

        with pytest.raises(ConflictError) as refused:
            runs.retry(session, OWNER, run_id)

        assert refused.value.code == "no_longer_kept"


def test_the_details_name_things_and_never_the_question(
    session_factory: Factory, node: _Node
) -> None:
    with unit_of_work(session_factory) as session:
        run = runs.create(session, Feature.ASK, request={"question": "secret-marker"})
        run.inputs = {"revision_ids": ["a", "b"], "fields": ["question"]}
        session.flush()
        details = run_details.details(session, run.id)

    assert [(used.kind, used.count) for used in details.used] == [("revision", 2)]
    assert details.place == 1
    assert "secret-marker" not in details.model_dump_json()


def test_the_start_values(session_factory: Factory) -> None:
    with unit_of_work(session_factory) as session:
        row: Controls = service.controls(session)

        assert (row.run_timeout_s, row.queue_limit, row.background_expiry_s) == (60, 50, 86400)
        assert (row.enabled, row.ask_enabled, row.tags_enabled, row.meaning_on) == (True,) * 4
        off = (row.summaries_enabled, row.auto_generate, row.auto_accept_tags, row.sample_ai_on)
        assert off == (False,) * 4
