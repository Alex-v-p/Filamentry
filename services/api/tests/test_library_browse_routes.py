"""The routes for browsing and organising, as the web app calls them."""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.settings import get_settings
from filamentry.demo.data import fixed_id
from filamentry.demo.seed import load_demo
from filamentry.main import create_app

pytestmark = pytest.mark.postgres

BASE = "/api/v1/library"
SLEEVE = str(fixed_id("model:sleeve"))


@pytest.fixture
def demo(client: TestClient, session_factory: sessionmaker[Session]) -> TestClient:
    with session_factory.begin() as session:
        load_demo(session)

    return client


def test_filters_repeat_and_the_list_comes_in_parts(demo: TestClient) -> None:
    params = {"materials": ["PETG", "unknown"], "limit": 3, "offset": 6, "sort": "name"}
    answer = demo.get(f"{BASE}/models", params=params).json()

    assert (answer["total"], len(answer["items"]), answer["search"]) == (8, 2, None)
    assert demo.get(f"{BASE}/models", params={"no_such_filter": 1}).status_code == 422
    assert demo.get(f"{BASE}/models", params={"text": "x" * 201}).status_code == 422


def test_a_search_result_says_why_it_matched(demo: TestClient) -> None:
    answer = demo.get(f"{BASE}/models", params={"text": "ethernt"}).json()
    [item] = answer["items"]
    [reason] = item["reasons"]

    assert answer["search"] == {
        "layout": "one",
        "corrections": [{"typed": "ethernt", "used": "ethernet"}],
        "matched_fields": ["name"],
    }
    assert reason == {
        "field": "name",
        "text": "Split Ethernet sleeve",
        "ranges": [{"start": 6, "end": 14}],
        "part_id": None,
    }
    assert [Decimal(side) for side in item["size_mm"].values()] == [25, 27, 12]
    assert item["is_demo"]
    assert item["filaments"][0]["colour_name"] == "Black"


def test_the_other_reads(demo: TestClient) -> None:
    def read(path: str, **params: object) -> dict[str, object]:
        answer = demo.get(f"{BASE}/{path}", params=params)
        assert answer.status_code == 200, answer.text
        body: dict[str, object] = answer.json()

        return body

    assert read("counts")["all_models"] == 13
    assert read("choices", colours="White")["total"] == 6
    assert read("near-misses", text="bracket")["suggested_tags"]
    assert read("suggestions", text="sle")["models"]
    assert read("tags")["suggestions_waiting"] == 5
    assert read("other-names", limit=2)["total"] == 5
    assert len(read("collections")) == 5
    assert len(read("saved-searches")) == 1


def test_a_changed_name_can_be_undone_from_its_answer(demo: TestClient) -> None:
    [workshop] = [
        one for one in demo.get(f"{BASE}/collections").json() if one["name"] == "Workshop"
    ]
    path = f"{BASE}/collections/{workshop['id']}"
    renamed = demo.patch(path, json={"name": " Shed ", "version": workshop["version"]}).json()
    stale = demo.patch(path, json={"name": "Barn", "version": workshop["version"]})
    taken = demo.patch(path, json={"name": "storage", "version": workshop["version"] + 1})

    assert renamed["models"] == 4
    assert stale.json()["code"] == "changed_elsewhere"
    assert (taken.status_code, taken.json()["context"]["name"]) == (409, "Storage")

    undone = demo.post(f"{BASE}/undo/{renamed['event_id']}").json()
    names = [one["name"] for one in demo.get(f"{BASE}/collections").json()]

    assert "Workshop" in names
    assert demo.post(f"{BASE}/undo/{renamed['event_id']}").json()["code"] == "already_undone"
    assert demo.post(f"{BASE}/undo/{undone['event_id']}").status_code == 200


def test_searches_are_remembered_and_lead_to_an_offer(demo: TestClient) -> None:
    for text in ("cable tunnel", "sleeve"):
        assert demo.post(f"{BASE}/recent-searches", json={"text": text}).status_code == 204

    recent = [one["text"] for one in demo.get(f"{BASE}/recent-searches").json()]
    demo.post(f"{BASE}/models/{SLEEVE}/opened", json={"search_text": "sleeve"})
    offer = demo.get(f"{BASE}/name-offer", params={"model_id": SLEEVE}).json()

    assert recent == ["sleeve", "cable tunnel"]
    assert offer == {"model_id": SLEEVE, "text": "cable tunnel"}

    demo.post(f"{BASE}/name-offer/decline", json=offer)
    assert demo.get(f"{BASE}/name-offer", params={"model_id": SLEEVE}).json() is None

    assert demo.delete(f"{BASE}/recent-searches").status_code == 204
    assert demo.get(f"{BASE}/recent-searches").json() == []


def test_a_saved_search_keeps_filters_the_library_does_not_know(client: TestClient) -> None:
    filters = {"materials": ["PETG"], "max_grams": "50", "fits_on_hand": "free", "text": "clip"}
    created = client.post(f"{BASE}/saved-searches", json={"name": "Small", "filters": filters})
    unknown = client.post(
        f"{BASE}/saved-searches", json={"name": "Odd", "filters": {"no_such_filter": 1}}
    )
    [search] = client.get(f"{BASE}/saved-searches").json()

    assert (created.status_code, unknown.status_code) == (201, 422)
    assert {name: search["filters"][name] for name in filters} == filters


@pytest.fixture
def locked_client(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    get_settings.cache_clear()

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.mark.parametrize(
    "path",
    [
        "models",
        "choices",
        "counts",
        "suggestions?text=a",
        "near-misses",
        "recent-searches",
        "tags",
        "other-names",
        "collections",
        "saved-searches",
        f"models/{SLEEVE}/download",
    ],
)
def test_nothing_of_the_library_is_read_without_a_session(
    locked_client: TestClient, path: str
) -> None:
    assert locked_client.get(f"{BASE}/{path}").status_code == 401
