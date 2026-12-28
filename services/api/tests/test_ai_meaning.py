"""Search by meaning (D8), with prepared vectors. Nothing here says how good it is with a real
embedding model: none was tried."""

import logging
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.activity.models import ActivityRecord
from filamentry.ai import jobs_meaning, meaning, meaning_check, runs, service, turns
from filamentry.ai.contracts import AiState, Feature, RunItemState, RunStarter, RunStatus
from filamentry.ai.meaning_models import MeaningText
from filamentry.ai.models import Controls, Run
from filamentry.ai.providers.sample import SampleProvider
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import JobRegistry, Lane, enqueue, run_next_job
from filamentry.core.settings import get_settings
from filamentry.demo.library_data import MODELS
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, TagState
from filamentry.library.meaning_texts import last_changes
from filamentry.library.models import Model, Part, Tag
from tests.test_ai_routes import _answer_with, _set_up_node

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]

SEARCH = "/api/v1/ai/meaning"


class _Node:
    """A node whose vectors are those of the sample AI, under the name of its own model."""

    def __init__(self, patch: pytest.MonkeyPatch, model: str) -> None:
        _set_up_node(patch, embedding=model)
        self.asked = _answer_with(patch, self._answer)
        self.is_asleep = False
        self.batches: list[list[str]] = []
        self.before_answer: Callable[[httpx.Request, list[str]], httpx.Response | None] = (
            lambda request, texts: None
        )

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if self.is_asleep:
            raise httpx.ConnectError("asleep", request=request)

        texts = httpx.Response(200, content=request.content).json()["input"]
        self.batches.append(texts)
        response = self.before_answer(request, texts)

        if response is not None:
            return response

        vectors = SampleProvider().embeddings(texts, timeout_s=1, checkpoint=lambda: None)
        data = [{"index": index, "embedding": one} for index, one in enumerate(vectors)]

        return httpx.Response(200, json={"data": data})


@pytest.fixture
def node(monkeypatch: pytest.MonkeyPatch) -> _Node:
    return _Node(monkeypatch, "embed-one")


def _add(factory: Factory, *names: str) -> list[UUID]:
    with unit_of_work(factory) as session:
        return [library.create_model(session, OWNER, NewModel(name)).model_id for name in names]


def _run_comparison(factory: Factory) -> bool:
    registry = JobRegistry()
    jobs_meaning.register(registry)

    return run_next_job(factory, registry)


def _compare(factory: Factory) -> None:
    meaning.compare(factory)
    _run_comparison(factory)


def _meaning_runs(factory: Factory) -> list[Run]:
    with factory() as session:
        query = select(Run).where(Run.feature == Feature.MEANING).order_by(Run.created_at, Run.id)

        return list(session.scalars(query))


def _rename(factory: Factory, model_id: UUID, name: str) -> None:
    # Straight into the table: the job only looks at what the texts are now.
    with unit_of_work(factory) as session:
        session.execute(update(Model).where(Model.id == model_id).values(name=name))


def _compared(factory: Factory) -> list[tuple[str, str | None]]:
    with factory() as session:
        rows = session.execute(select(MeaningText.text, MeaningText.embedding_model))

        return sorted((text, model) for text, model in rows)


def _search(client: TestClient, question: str) -> dict[str, object]:
    answer = client.post(SEARCH, json={"question": question})
    assert answer.status_code == 200, answer.text

    return answer.json()  # type: ignore[no-any-return]


def _names(found: dict[str, object]) -> Sequence[str]:
    return [item["name"] for item in found["items"]]  # type: ignore[attr-defined]


def test_wires_finds_a_cable_with_that_pair_as_its_reason(
    session_factory: Factory, client: TestClient, node: _Node
) -> None:
    _add(session_factory, "Cable", "Headphone hook")
    _compare(session_factory)

    found = _search(client, "something to hold wires in place")

    assert _names(found) == ["Cable"]
    assert found["items"][0]["reason"] == {  # type: ignore[index]
        "word": "wires",
        "field": "name",
        "text": "Cable",
    }
    assert (found["state"], found["models_ready"], found["models_total"]) == ("ready", 2, 2)
    assert found["is_first_clearly_closest"] is True
    assert len(_meaning_runs(session_factory)) == 1


def test_a_model_that_the_word_search_shows_is_left_out(
    session_factory: Factory, client: TestClient, node: _Node
) -> None:
    _add(session_factory, "Cable")
    _compare(session_factory)

    assert _search(client, "cable")["items"] == []


def test_look_alikes_are_no_reason(
    session_factory: Factory, client: TestClient, node: _Node
) -> None:
    _add(session_factory, "Hook")
    _compare(session_factory)

    assert _search(client, "hold")["items"] == []


def test_at_most_six_and_none_of_them_stands_out(
    session_factory: Factory, client: TestClient, node: _Node
) -> None:
    _add(session_factory, *(["Cable"] * 8))
    _compare(session_factory)

    found = _search(client, "wires")

    assert len(_names(found)) == 6
    assert found["is_first_clearly_closest"] is False


def test_a_changed_text_is_compared_again_and_the_old_one_is_no_reason(
    session_factory: Factory, client: TestClient, node: _Node
) -> None:
    [model_id] = _add(session_factory, "Cable")
    _compare(session_factory)
    _rename(session_factory, model_id, "Tray")

    stale = _search(client, "wires")
    assert (stale["items"], stale["state"]) == ([], "building")

    _compare(session_factory)

    assert _compared(session_factory) == [("Tray", "embed-one")]
    assert _names(_search(client, "box")) == ["Tray"]


def test_an_unchanged_library_is_not_asked_about_again(
    session_factory: Factory, node: _Node
) -> None:
    _add(session_factory, "Cable")
    _compare(session_factory)
    _compare(session_factory)

    assert len(node.asked) == 1
    [run] = _meaning_runs(session_factory)
    assert (run.status, run.started_by, run.model_name) == (
        RunStatus.SUCCEEDED,
        RunStarter.APP,
        "embed-one",
    )


def test_vectors_of_another_embedding_model_are_never_compared(
    session_factory: Factory, client: TestClient, node: _Node, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add(session_factory, "Cable")
    _compare(session_factory)
    monkeypatch.setenv("FILAMENTRY_AI_EMBEDDING_MODEL", "embed-two")
    get_settings.cache_clear()
    asked = len(node.asked)

    found = _search(client, "wires")

    assert (found["items"], found["state"], found["models_ready"]) == ([], "building", 0)
    assert len(node.asked) == asked

    _compare(session_factory)

    assert _compared(session_factory) == [("Cable", "embed-two")]
    assert _names(_search(client, "wires")) == ["Cable"]


@pytest.mark.parametrize(("switch", "state"), [("enabled", "off"), ("meaning_on", "off")])
def test_switched_off_nothing_leaves_and_the_word_search_works(
    session_factory: Factory, client: TestClient, node: _Node, switch: str, state: str
) -> None:
    _add(session_factory, "Cable")

    with unit_of_work(session_factory) as session:
        service.controls(session)
        session.execute(update(Controls).values({switch: False}))

    _compare(session_factory)
    found = _search(client, "wires")

    assert (found["state"], found["items"], node.asked) == (state, [], [])
    assert client.get("/api/v1/library/models", params={"text": "cable"}).status_code == 200


def test_without_an_embedding_model_it_is_not_set_up(
    session_factory: Factory, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_up_node(monkeypatch)
    asked = _answer_with(monkeypatch, lambda request: httpx.Response(500))
    _add(session_factory, "Cable")
    _compare(session_factory)

    assert _search(client, "wires")["state"] == "not_set_up"
    assert asked == []


def test_a_node_that_sleeps_gives_no_answer_and_the_words_are_logged_nowhere(
    session_factory: Factory, client: TestClient, node: _Node, caplog: pytest.LogCaptureFixture
) -> None:
    _add(session_factory, "Cable")
    _compare(session_factory)
    node.is_asleep = True
    # The test client's own line holds the method and address, as the server's access log does.
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="httpx")

    found = _search(client, "wires zanzibar")

    assert (found["state"], found["items"]) == ("no_answer", [])
    assert any(SEARCH in record.getMessage() for record in caplog.records)
    assert "zanzibar" not in caplog.text


@pytest.mark.parametrize("was_compared", [True, False])
def test_a_changed_model_with_only_a_name_goes_before_the_waiting_ones(
    session_factory: Factory, node: _Node, was_compared: bool
) -> None:
    [model_id] = _add(session_factory, "Cable")

    if was_compared:
        _compare(session_factory)

    _add(session_factory, "Box", "Hook", "Clip")
    _rename(session_factory, model_id, "Tray")

    # A round that ends early has already forgotten the old name.
    node.is_asleep = True
    _compare(session_factory)
    node.is_asleep = False
    node.batches.clear()

    _compare(session_factory)

    assert node.batches[0] == ["Tray"]


def test_a_compared_model_goes_before_the_waiting_ones_in_the_same_round(
    session_factory: Factory, node: _Node
) -> None:
    [model_id] = _add(session_factory, "Cable")
    _compare(session_factory)
    _rename(session_factory, model_id, "Tray")
    # Newer than the rename: what was compared before still goes first.
    _add(session_factory, "Box", "Hook")
    node.batches.clear()

    _compare(session_factory)

    assert node.batches[0] == ["Tray"]


def test_an_edit_after_the_comparison_was_queued_goes_before_new_models(
    session_factory: Factory, node: _Node
) -> None:
    [model_id] = _add(session_factory, "Cable")
    _compare(session_factory)
    _add(session_factory, "Box", "Hook")
    meaning.compare(session_factory)
    _rename(session_factory, model_id, "Tray")
    node.batches.clear()

    _compare(session_factory)

    assert node.batches[0] == ["Tray"]
    assert {text for batch in node.batches for text in batch} == {"Box", "Hook", "Tray"}


def test_edit_comparisons_get_a_turn_before_tags_but_new_models_wait(
    session_factory: Factory, node: _Node
) -> None:
    [model_id] = _add(session_factory, "Cable")
    _compare(session_factory)
    _add(session_factory, "Box")
    meaning.compare(session_factory)
    _rename(session_factory, model_id, "Tray")
    meaning.compare(session_factory)
    node.batches.clear()

    registry = JobRegistry()
    jobs_meaning.register(registry)
    registry.handler("test.tags", lambda *_: node.batches.append(["tags"]), Lane.BACKGROUND)
    with unit_of_work(session_factory) as session:
        enqueue(session, "test.tags", {})

    assert run_next_job(session_factory, registry, lane=Lane.BACKGROUND)
    assert node.batches == [["Tray"]]
    assert run_next_job(session_factory, registry, lane=Lane.BACKGROUND)
    assert node.batches == [["Tray"], ["tags"]]
    assert run_next_job(session_factory, registry, lane=Lane.BACKGROUND)
    assert node.batches == [["Tray"], ["tags"], ["Box"]]


def test_the_sample_ai_only_compares_the_sample_models(
    session_factory: Factory, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    [sample, _] = _add(session_factory, "Cable", "Cable of my own")
    monkeypatch.setattr("filamentry.ai.sample_scope.demo_state.is_demo_data_loaded", lambda _: True)

    with unit_of_work(session_factory) as session:
        session.execute(update(Model).where(Model.id == sample).values(is_demo=True))
        service.controls(session)
        session.execute(update(Controls).values(sample_ai_on=True))

    _compare(session_factory)
    found = _search(client, "wires")

    assert [text for text, _ in _compared(session_factory)] == ["Cable"]
    samples = [(item["name"], item["sample"]) for item in found["items"]]  # type: ignore[attr-defined]
    assert samples == [("Cable", True)]


def test_the_check_says_whether_the_limit_suits_the_node() -> None:
    lines = meaning_check.report(SampleProvider())

    assert "D8 criterion 10: right" in lines
    assert "hold and hook: right" in lines


def test_only_visible_library_texts_can_be_reasons(
    session_factory: Factory, client: TestClient, node: _Node
) -> None:
    with unit_of_work(session_factory) as session:
        model = library.create_model(
            session, OWNER, NewModel("Accessory", aliases=("Cord",), notes="Box.")
        )
        session.get_one(Part, model.part_id).name = "Bracket"
        session.add_all(
            Tag(model_id=model.model_id, key=label.lower(), label=label, state=state)
            for label, state in (
                ("Tray", TagState.ACCEPTED),
                ("Cable", TagState.SUGGESTED),
                ("Clip", TagState.REJECTED),
            )
        )

    _compare(session_factory)

    assert {text for text, _ in _compared(session_factory)} == {
        "Accessory",
        "Cord",
        "Box.",
        "Bracket",
        "Tray",
    }
    found = _search(client, "wires")
    assert _names(found) == ["Accessory"]
    assert found["items"][0]["reason"] == {  # type: ignore[index]
        "word": "wires",
        "field": "other_name",
        "text": "Cord",
    }


@pytest.mark.parametrize("phrase", ["wires in place", "Größe", "étui"])
def test_a_reason_keeps_the_owners_original_words(
    session_factory: Factory, client: TestClient, node: _Node, phrase: str
) -> None:
    def vectors(request: httpx.Request, texts: list[str]) -> httpx.Response:
        data = [
            {
                "index": index,
                "embedding": [1.0, 0.0] if text in ("Accessory", phrase) else [0.0, 1.0],
            }
            for index, text in enumerate(texts)
        ]

        return httpx.Response(200, json={"data": data})

    node.before_answer = vectors
    _add(session_factory, "Accessory")
    _compare(session_factory)

    found = _search(client, f"something for {phrase}")

    assert _names(found) == ["Accessory"]
    assert found["items"][0]["reason"]["word"] == phrase  # type: ignore[index]


def test_demo_comb_uses_its_cable_tag(
    session_factory: Factory, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    comb = next(model for model in MODELS if model.key == "comb")
    monkeypatch.setattr("filamentry.ai.sample_scope.demo_state.is_demo_data_loaded", lambda _: True)

    with unit_of_work(session_factory) as session:
        model = library.create_model(session, OWNER, NewModel(comb.name, tags=comb.added_by_ai))
        session.get_one(Model, model.model_id).is_demo = True
        service.controls(session).sample_ai_on = True

    _compare(session_factory)
    found = _search(client, "something to hold wires in place")

    assert _names(found) == ["Cable comb, 7 slots"]
    assert found["items"][0]["sample"] is True  # type: ignore[index]
    assert found["items"][0]["reason"] == {  # type: ignore[index]
        "word": "wires",
        "field": "tag",
        "text": "cable",
    }

    with unit_of_work(session_factory) as session:
        service.controls(session).meaning_on = False

    assert _search(client, "something to hold wires in place")["items"] == []


def test_archived_models_are_omitted_even_with_stored_vectors(
    session_factory: Factory, client: TestClient, node: _Node
) -> None:
    [model_id] = _add(session_factory, "Cable")
    _compare(session_factory)

    with unit_of_work(session_factory) as session:
        session.get_one(Model, model_id).archived_at = utc_now()

    found = _search(client, "wires")
    assert (found["items"], found["models_total"]) == ([], 0)
    _compare(session_factory)
    assert len(_meaning_runs(session_factory)) == 1


def test_a_model_archived_between_reads_does_not_create_a_run(
    session_factory: Factory, node: _Node, monkeypatch: pytest.MonkeyPatch
) -> None:
    [model_id] = _add(session_factory, "Cable")

    def archive_then_read(session: Session) -> dict[UUID, datetime]:
        with unit_of_work(session_factory) as other_session:
            other_session.get_one(Model, model_id).archived_at = utc_now()

        return last_changes(session)

    monkeypatch.setattr(meaning, "last_changes", archive_then_read)
    _compare(session_factory)

    assert _meaning_runs(session_factory) == []
    assert node.asked == []


def test_search_gives_up_when_someone_else_holds_the_turn(
    session_factory: Factory, client: TestClient, node: _Node
) -> None:
    _add(session_factory, "Cable")
    _compare(session_factory)
    node.batches.clear()

    with turns.turn(turns.Queue.BACKGROUND, until=utc_now() + timedelta(seconds=5)):
        found = _search(client, "wires")

    assert (found["state"], found["items"], node.batches) == ("no_answer", [], [])


@pytest.mark.parametrize("compare_first", [False, True])
def test_comparison_does_not_count_towards_the_queue_limit(
    session_factory: Factory, client: TestClient, node: _Node, compare_first: bool
) -> None:
    _add(session_factory, "Cable")
    with unit_of_work(session_factory) as session:
        service.controls(session).queue_limit = 1

    if compare_first:
        meaning.compare(session_factory)

    with unit_of_work(session_factory) as session:
        runs.create(session, Feature.TAGS, request={})

    meaning.compare(session_factory)
    [run] = _meaning_runs(session_factory)
    latest = client.get("/api/v1/ai/latest-runs").json()
    [row] = [row for row in latest["waiting"] if row["sort"] == "meaning"]
    assert (row["id"], row["button"]) == (str(run.id), "cancel")


@pytest.mark.parametrize("switch_off", [False, True])
def test_cancelling_a_running_comparison_discards_its_reply(
    session_factory: Factory, client: TestClient, node: _Node, switch_off: bool
) -> None:
    _add(session_factory, "Cable")
    meaning.compare(session_factory)
    [run] = _meaning_runs(session_factory)

    def cancel(request: httpx.Request, texts: list[str]) -> None:
        if switch_off:
            settings = client.get("/api/v1/ai/settings").json()
            saved = client.put("/api/v1/ai/settings", json={**settings, "meaning_on": False})
            assert saved.status_code == 200
            assert saved.json()["cancelled_run_ids"] == [str(run.id)]
        else:
            answer = client.post(f"/api/v1/ai/runs/{run.id}/cancel")
            assert answer.status_code == 200

    node.before_answer = cancel
    assert _run_comparison(session_factory)

    [cancelled] = _meaning_runs(session_factory)
    assert cancelled.status == RunStatus.CANCELLED
    assert cancelled.error_code == ("feature_off" if switch_off else None)
    assert _compared(session_factory) == []


def test_a_timed_out_batch_is_retried_in_smaller_pieces(
    session_factory: Factory, node: _Node
) -> None:
    with unit_of_work(session_factory) as session:
        library.create_model(session, OWNER, NewModel("Cable", aliases=("Cord",)))

    def only_one(request: httpx.Request, texts: list[str]) -> None:
        if len(texts) > 1:
            raise httpx.ReadTimeout("too many", request=request)

    node.before_answer = only_one
    _compare(session_factory)

    assert node.batches == [["Cable", "Cord"], ["Cable"], ["Cord"]]
    [run] = _meaning_runs(session_factory)
    assert run.status == RunStatus.SUCCEEDED


def test_a_model_that_always_times_out_moves_behind_other_models(
    session_factory: Factory, node: _Node
) -> None:
    _add(session_factory, "Cable", "Slow")

    def too_slow(request: httpx.Request, texts: list[str]) -> None:
        if "Slow" in texts:
            raise httpx.ReadTimeout("slow", request=request)

    node.before_answer = too_slow
    _compare(session_factory)
    assert node.batches == [["Slow"]]

    _compare(session_factory)
    assert node.batches == [["Slow"], ["Cable"], ["Slow"]]
    assert _compared(session_factory) == [("Cable", "embed-one")]
    assert [run.status for run in _meaning_runs(session_factory)] == [RunStatus.TIMED_OUT] * 2


def test_consecutive_rejections_back_off_and_keep_owner_text_private(
    session_factory: Factory, node: _Node, caplog: pytest.LogCaptureFixture
) -> None:
    marker = "zanzibar"
    _add(session_factory, *(f"{marker} {number}" for number in range(5)))
    node.before_answer = lambda request, texts: httpx.Response(400, text=marker)

    _compare(session_factory)
    _compare(session_factory)

    assert len(node.batches) == 3
    [run] = _meaning_runs(session_factory)
    assert run.status == RunStatus.FAILED
    assert run.error is not None and marker not in run.error
    records = [record for record in caplog.records if record.name == meaning.__name__]
    assert len(records) == 1
    assert marker not in caplog.text

    with unit_of_work(session_factory) as session:
        [failure] = session.scalars(
            select(ActivityRecord).where(ActivityRecord.action == "ai.run_failed")
        ).all()
        assert marker not in str((failure.sentence, failure.detail, failure.items, failure.ai))
        session.get_one(Run, run.id).finished_at = utc_now() - timedelta(minutes=3)

    node.before_answer = lambda request, texts: None
    _compare(session_factory)

    assert len(_compared(session_factory)) == 5


@pytest.mark.parametrize("already_done", [False, True])
def test_undo_restores_the_original_and_folds_in_replacement_work(
    session_factory: Factory, client: TestClient, node: _Node, already_done: bool
) -> None:
    [original_model] = _add(session_factory, "Cord" if already_done else "Cable")
    meaning.compare(session_factory)
    [original] = _meaning_runs(session_factory)
    if already_done:
        with unit_of_work(session_factory) as session:
            [item] = runs.items_of(session, original.id)
            item.state = RunItemState.DONE
            item.finished_at = utc_now()

    assert client.post(f"/api/v1/ai/runs/{original.id}/cancel").status_code == 200
    if already_done:
        _rename(session_factory, original_model, "Cable")

    [added_model] = _add(session_factory, "Tray")
    meaning.compare(session_factory)
    _, replacement = _meaning_runs(session_factory)

    undo = client.post("/api/v1/ai/runs/put-back", json={"run_ids": [str(original.id)]})

    assert undo.status_code == 200
    assert undo.json()["put_back"] == 1
    restored, replaced = _meaning_runs(session_factory)
    assert (restored.id, replaced.id) == (original.id, replacement.id)
    assert (restored.status, replaced.status) == (RunStatus.QUEUED, RunStatus.CANCELLED)
    with session_factory() as session:
        items = runs.items_of(session, original.id)
        assert [(item.model_id, item.state) for item in items] == [
            (original_model, RunItemState.WAITING),
            (added_model, RunItemState.WAITING),
        ]

    assert _run_comparison(session_factory)
    assert _compared(session_factory) == [("Cable", "embed-one"), ("Tray", "embed-one")]
    assert not _run_comparison(session_factory)


def test_retry_reuses_an_open_comparison(
    session_factory: Factory, client: TestClient, node: _Node
) -> None:
    _add(session_factory, "Cable")
    meaning.compare(session_factory)
    [original] = _meaning_runs(session_factory)
    assert client.post(f"/api/v1/ai/runs/{original.id}/cancel").status_code == 200
    meaning.compare(session_factory)
    _, replacement = _meaning_runs(session_factory)

    retry = client.post(f"/api/v1/ai/runs/{original.id}/retry")

    assert retry.status_code == 200
    assert retry.json()["id"] == str(replacement.id)
    assert [run.status for run in _meaning_runs(session_factory)] == [
        RunStatus.CANCELLED,
        RunStatus.QUEUED,
    ]


@pytest.mark.parametrize("cleanup", [False, True])
def test_a_comparison_that_never_gets_a_turn_expires(
    session_factory: Factory, node: _Node, monkeypatch: pytest.MonkeyPatch, cleanup: bool
) -> None:
    _add(session_factory, "Cable")
    monkeypatch.setattr(meaning, "_TURN_WAIT_S", 0)
    _compare(session_factory)
    [running] = _meaning_runs(session_factory)
    assert running.status == RunStatus.RUNNING

    with unit_of_work(session_factory) as session:
        session.get_one(Run, running.id).expires_at = utc_now() - timedelta(seconds=1)
        if cleanup:
            assert runs.drop_expired(session) == 1

    assert _run_comparison(session_factory) == (not cleanup)

    [expired] = _meaning_runs(session_factory)
    assert expired.status == RunStatus.TIMED_OUT
    assert expired.error_code == "ai_timed_out"
    assert node.asked == []
    meaning.compare(session_factory)
    assert [run.status for run in _meaning_runs(session_factory)] == [
        RunStatus.TIMED_OUT,
        RunStatus.QUEUED,
    ]


def test_a_failed_meaning_test_blocks_a_waiting_comparison(
    session_factory: Factory, node: _Node, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add(session_factory, "Cable")
    turn = turns.turn

    @contextmanager
    def fail_before_turn(
        queue: turns.Queue,
        *,
        until: datetime,
        run_id: UUID | None = None,
        checkpoint: Callable[[], None] = lambda: None,
    ) -> Iterator[None]:
        with unit_of_work(session_factory) as session:
            service.store_health(session, AiState.READY, None)
            service.store_test(
                session,
                [{"step": "meaning", "outcome": "failed", "reason": "ai_invalid_reply"}],
                utc_now(),
            )
        with turn(queue, until=until, run_id=run_id, checkpoint=checkpoint):
            yield

    with monkeypatch.context() as patch:
        patch.setattr(turns, "turn", fail_before_turn)
        _compare(session_factory)

    [blocked] = _meaning_runs(session_factory)
    assert (blocked.status, blocked.error_code) == (RunStatus.CANCELLED, "ai_test_failed")
    assert node.asked == []
    meaning.compare(session_factory)
    assert len(_meaning_runs(session_factory)) == 1

    with unit_of_work(session_factory) as session:
        service.store_test(session, [{"step": "meaning", "outcome": "passed"}], utc_now())

    _compare(session_factory)
    assert _compared(session_factory) == [("Cable", "embed-one")]


def test_timeout_splitting_shares_one_model_deadline(
    session_factory: Factory, node: _Node, monkeypatch: pytest.MonkeyPatch
) -> None:
    with unit_of_work(session_factory) as session:
        library.create_model(session, OWNER, NewModel("Cable", aliases=("Cord",)))
        service.controls(session).run_timeout_s = 5

    now = utc_now()
    timeouts: list[float] = []

    def takes_time(request: httpx.Request, texts: list[str]) -> None:
        nonlocal now
        timeouts.append(request.extensions["timeout"]["read"])
        now += timedelta(seconds=2.5 if len(texts) > 1 else 1)
        if texts != ["Cable"]:
            raise httpx.ReadTimeout("too slow", request=request)

    monkeypatch.setattr(meaning, "utc_now", lambda: now)
    node.before_answer = takes_time
    _compare(session_factory)

    assert timeouts == [2.5, 2.5, 1.5]
    assert node.batches == [["Cable", "Cord"], ["Cable"], ["Cord"]]
    [timed_out] = _meaning_runs(session_factory)
    assert timed_out.status == RunStatus.TIMED_OUT
    assert _compared(session_factory) == [("Cable", "embed-one")]


def test_an_archived_queued_model_leaves_an_incomplete_run(
    session_factory: Factory, node: _Node
) -> None:
    [model_id] = _add(session_factory, "Cable")
    meaning.compare(session_factory)

    with unit_of_work(session_factory) as session:
        session.get_one(Model, model_id).archived_at = utc_now()

    assert _run_comparison(session_factory)
    [run] = _meaning_runs(session_factory)
    assert (run.status, run.error_code) == (RunStatus.FAILED, "model_unavailable")
    assert run.error is not None and "archived or deleted" in run.error
    assert node.asked == []
