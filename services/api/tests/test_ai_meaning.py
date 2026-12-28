"""Search by meaning (D8), with prepared vectors. Nothing here says how good it is with a real
embedding model: none was tried."""

import logging
from collections.abc import Sequence
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai import meaning, meaning_check, service
from filamentry.ai.meaning_models import MeaningText
from filamentry.ai.models import Controls
from filamentry.ai.providers.sample import SampleProvider
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from filamentry.library.models import Model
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

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if self.is_asleep:
            raise httpx.ConnectError("asleep", request=request)

        texts = httpx.Response(200, content=request.content).json()["input"]
        self.batches.append(texts)
        vectors = SampleProvider().embeddings(texts, timeout_s=1, checkpoint=lambda: None)
        data = [{"index": index, "embedding": one} for index, one in enumerate(vectors)]

        return httpx.Response(200, json={"data": data})


@pytest.fixture
def node(monkeypatch: pytest.MonkeyPatch) -> _Node:
    return _Node(monkeypatch, "embed-one")


def _add(factory: Factory, *names: str) -> list[UUID]:
    with unit_of_work(factory) as session:
        return [library.create_model(session, OWNER, NewModel(name)).model_id for name in names]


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
    meaning.compare(session_factory)

    found = _search(client, "something to hold wires in place")

    assert _names(found) == ["Cable"]
    assert found["items"][0]["reason"] == {"word": "wires", "field": "name", "text": "Cable"}  # type: ignore[index]
    assert (found["state"], found["models_ready"], found["models_total"]) == ("ready", 2, 2)
    assert found["is_first_clearly_closest"] is True


def test_a_model_that_the_word_search_shows_is_left_out(
    session_factory: Factory, client: TestClient, node: _Node
) -> None:
    _add(session_factory, "Cable")
    meaning.compare(session_factory)

    assert _search(client, "cable")["items"] == []


def test_look_alikes_are_no_reason(
    session_factory: Factory, client: TestClient, node: _Node
) -> None:
    _add(session_factory, "Hook")
    meaning.compare(session_factory)

    assert _search(client, "hold")["items"] == []


def test_at_most_six_and_none_of_them_stands_out(
    session_factory: Factory, client: TestClient, node: _Node
) -> None:
    _add(session_factory, *(["Cable"] * 8))
    meaning.compare(session_factory)

    found = _search(client, "wires")

    assert len(_names(found)) == 6
    assert found["is_first_clearly_closest"] is False


def test_a_changed_text_is_compared_again_and_the_old_one_is_no_reason(
    session_factory: Factory, client: TestClient, node: _Node
) -> None:
    [model_id] = _add(session_factory, "Cable")
    meaning.compare(session_factory)
    _rename(session_factory, model_id, "Tray")

    stale = _search(client, "wires")
    assert (stale["items"], stale["state"]) == ([], "building")

    meaning.compare(session_factory)

    assert _compared(session_factory) == [("Tray", "embed-one")]
    assert _names(_search(client, "box")) == ["Tray"]


def test_an_unchanged_library_is_not_asked_about_again(
    session_factory: Factory, node: _Node
) -> None:
    _add(session_factory, "Cable")
    meaning.compare(session_factory)
    meaning.compare(session_factory)

    assert len(node.asked) == 1


def test_vectors_of_another_embedding_model_are_never_compared(
    session_factory: Factory, client: TestClient, node: _Node, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add(session_factory, "Cable")
    meaning.compare(session_factory)
    monkeypatch.setenv("FILAMENTRY_AI_EMBEDDING_MODEL", "embed-two")
    get_settings.cache_clear()
    asked = len(node.asked)

    found = _search(client, "wires")

    assert (found["items"], found["state"], found["models_ready"]) == ([], "building", 0)
    assert len(node.asked) == asked

    meaning.compare(session_factory)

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

    meaning.compare(session_factory)
    found = _search(client, "wires")

    assert (found["state"], found["items"], node.asked) == (state, [], [])
    assert client.get("/api/v1/library/models", params={"text": "cable"}).status_code == 200


def test_without_an_embedding_model_it_is_not_set_up(
    session_factory: Factory, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_up_node(monkeypatch)
    asked = _answer_with(monkeypatch, lambda request: httpx.Response(500))
    _add(session_factory, "Cable")
    meaning.compare(session_factory)

    assert _search(client, "wires")["state"] == "not_set_up"
    assert asked == []


def test_a_node_that_sleeps_gives_no_answer_and_the_words_are_logged_nowhere(
    session_factory: Factory, client: TestClient, node: _Node, caplog: pytest.LogCaptureFixture
) -> None:
    _add(session_factory, "Cable")
    meaning.compare(session_factory)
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
        meaning.compare(session_factory)

    _add(session_factory, "Box", "Hook", "Clip")
    _rename(session_factory, model_id, "Tray")

    # A round that ends early has already forgotten the old name.
    node.is_asleep = True
    meaning.compare(session_factory)
    node.is_asleep = False
    node.batches.clear()

    meaning.compare(session_factory)

    assert node.batches[0] == ["Tray"]


def test_a_compared_model_goes_before_the_waiting_ones_in_the_same_round(
    session_factory: Factory, node: _Node
) -> None:
    [model_id] = _add(session_factory, "Cable")
    meaning.compare(session_factory)
    _rename(session_factory, model_id, "Tray")
    # Newer than the rename: what was compared before still goes first.
    _add(session_factory, "Box", "Hook")
    node.batches.clear()

    meaning.compare(session_factory)

    assert node.batches[0] == ["Tray"]


def test_the_sample_ai_only_compares_the_sample_models(
    session_factory: Factory, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    [sample, _] = _add(session_factory, "Cable", "Cable of my own")
    monkeypatch.setattr("filamentry.ai.sample_scope.demo_state.is_demo_data_loaded", lambda _: True)

    with unit_of_work(session_factory) as session:
        session.execute(update(Model).where(Model.id == sample).values(is_demo=True))
        service.controls(session)
        session.execute(update(Controls).values(sample_ai_on=True))

    meaning.compare(session_factory)
    found = _search(client, "wires")

    assert [text for text, _ in _compared(session_factory)] == ["Cable"]
    assert [(item["name"], item["sample"]) for item in found["items"]] == [("Cable", True)]  # type: ignore[attr-defined]


def test_the_check_says_whether_the_limit_suits_the_node() -> None:
    lines = meaning_check.report(SampleProvider())

    assert "D8 criterion 10: right" in lines
    assert "hold and hook: right" in lines
