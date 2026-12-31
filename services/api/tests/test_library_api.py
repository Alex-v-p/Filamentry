"""The library's routes: links, files, repeats and two devices (T2, F18, F19)."""

import io
import uuid
from decimal import Decimal
from typing import Any
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.settings import get_settings
from filamentry.library import service as library
from filamentry.library.contracts import (
    DerivativeKind,
    FileRole,
    GeometryFacts,
    NewModel,
    NewModelFile,
)

pytestmark = pytest.mark.postgres

BASE = "/api/v1/library"


def post(client: TestClient, path: str, body: Any, key: str | None = None) -> Any:
    headers = {"Idempotency-Key": key or str(uuid.uuid4())}

    return client.post(f"{BASE}{path}", json=body, headers=headers)


def create(client: TestClient, name: str, **values: Any) -> str:
    response = post(client, "/models", {"name": name, **values})

    assert response.status_code == 201, response.text

    return str(response.json()["model_id"])


def test_a_link_can_be_saved_before_anything_is_downloaded(client: TestClient) -> None:
    model_id = create(client, "Fan guard", source_url="https://example.invalid/guard")

    again = post(
        client, "/models", {"name": "Guard", "source_url": "http://www.example.invalid/guard/"}
    )
    listed = client.get(f"{BASE}/models", params={"text": "fan guard"}).json()["items"][0]
    matches = client.get(f"{BASE}/links/for-file", params={"file_name": "fan_guard_v2.stl"})

    assert again.json()["same_link"][0]["model_id"] == model_id
    assert listed["preview_state"] == "link_only"
    assert listed["last_print"] is None
    assert model_id in [match["model_id"] for match in matches.json()["matches"]]


@pytest.mark.parametrize(
    "url",
    ["javascript:alert(1)", "file:///etc/passwd", "https://user:pw@host.invalid", "http://"],
)
def test_only_web_links_are_accepted(client: TestClient, url: str) -> None:
    response = post(client, "/models", {"name": "Guard", "source_url": url})

    assert response.status_code == 422
    assert client.get(f"{BASE}/models").json()["total"] == 0


def test_a_repeated_create_makes_one_model(client: TestClient) -> None:
    first = post(client, "/models", {"name": "Guard"}, key="the-same-key")
    second = post(client, "/models", {"name": "Guard"}, key="the-same-key")

    assert first.json() == second.json()
    assert client.get(f"{BASE}/models").json()["total"] == 1


def test_an_edit_of_an_old_version_is_refused_but_a_favourite_is_not_an_edit(
    client: TestClient,
) -> None:
    model_id = create(client, "Guard")
    detail = client.get(f"{BASE}/models/{model_id}").json()
    edit = {
        name: detail[name]
        for name in (
            "version",
            "name",
            "description",
            "creator",
            "origin",
            "licence",
            "attribution",
            "notes",
            "aliases",
            "collections",
        )
    }
    client.put(f"{BASE}/models/{model_id}/favourite", json={"favourite": True})

    saved = client.patch(f"{BASE}/models/{model_id}", json={**edit, "aliases": ["grille"]})
    stale = client.patch(f"{BASE}/models/{model_id}", json={**edit, "name": "Other"})

    assert saved.status_code == 200
    assert saved.json()["favourite"]
    assert stale.json()["code"] == "changed_elsewhere"


def test_bulk_changes_reach_every_model_and_show_in_the_choices(client: TestClient) -> None:
    ids = [create(client, "One"), create(client, "Two")]

    post(client, "/bulk/tags", {"model_ids": ids, "add": ["PETG"]})
    storage = post(client, "/collections", {"name": "Storage"}).json()["id"]
    post(client, "/bulk/collections", {"model_ids": ids, "add": [storage]})
    choices = client.get(f"{BASE}/choices").json()

    assert [(one["label"], one["count"]) for one in choices["tags"]] == [("PETG", 2)]
    assert choices["collections"] == [
        {"value": storage, "label": "Storage", "count": 2},
        {"value": "none", "label": "none", "count": 0},
    ]
    assert choices["total"] == 2


def test_two_revisions_are_compared_with_unknown_left_empty(client: TestClient) -> None:
    created = post(client, "/models", {"name": "Sleeve"}).json()
    path = f"/parts/{created['part_id']}/revisions"
    first = post(client, path, {"label": "a", "fit": "poor_fit"}).json()["id"]
    second = post(client, path, {"label": "b"}).json()["id"]

    compared = client.get(f"{BASE}/revisions/{first}/compare/{second}").json()

    assert compared["first"]["fit"] == "poor_fit"
    assert compared["second"]["size_mm"] is None
    assert compared["size_difference_mm"] is None


def test_revisions_with_recorded_sizes_are_compared_side_by_side(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    created = post(client, "/models", {"name": "Sleeve"}).json()
    path = f"/parts/{created['part_id']}/revisions"
    revisions = {label: post(client, path, {"label": label}).json()["id"] for label in "ab"}

    with session_factory() as session, session.begin():
        for label, height in (("a", 18), ("b", 12)):
            stored = library.store_file(session, io.BytesIO(label.encode()))
            library.attach_file(
                session,
                OWNER,
                NewModelFile(
                    uuid.UUID(created["model_id"]),
                    uuid.UUID(revisions[label]),
                    stored.id,
                    f"sleeve-{label}.stl",
                    FileRole.MODEL,
                ),
            )
            sides = (Decimal(25), Decimal(27), Decimal(height))
            library.record_geometry(session, stored.id, GeometryFacts(*sides, "mm", None, 12, 2))

    compared = client.get(f"{BASE}/revisions/{revisions['a']}/compare/{revisions['b']}").json()

    def sides_of(size: dict[str, str]) -> list[Decimal]:
        return [Decimal(size[axis]) for axis in "xyz"]

    assert sides_of(compared["first"]["size_mm"]) == [25, 27, 18]
    assert sides_of(compared["second"]["size_mm"]) == [25, 27, 12]
    assert sides_of(compared["size_difference_mm"]) == [0, 0, -6]


def test_a_source_link_can_be_changed_and_removed(client: TestClient) -> None:
    model_id = create(client, "Guard", source_url="https://example.invalid/one")
    path = f"/models/{model_id}/sources"
    second = post(client, path, {"url": "https://example.invalid/two"}).json()["id"]

    def urls() -> list[str]:
        return [link["url"] for link in client.get(f"{BASE}/models/{model_id}").json()["sources"]]

    taken = client.put(f"{BASE}/sources/{second}", json={"url": "http://example.invalid/one/"})
    changed = client.put(f"{BASE}/sources/{second}", json={"url": "https://example.invalid/3"})

    assert (taken.status_code, changed.status_code) == (409, 200)
    assert urls() == ["https://example.invalid/one", "https://example.invalid/3"]

    client.delete(f"{BASE}/sources/{second}")

    assert urls() == ["https://example.invalid/one"]


def test_pages_behind_a_hash_route_are_different_links(client: TestClient) -> None:
    model_id = create(client, "Guard", source_url="https://example.invalid/#/model/1")
    path = f"/models/{model_id}/sources"

    other = post(client, path, {"url": "https://example.invalid/#/model/2"}).json()
    again = post(client, path, {"url": "https://example.invalid/#/model/2"}).json()

    assert (other["already_saved"], again["already_saved"]) == (False, True)
    assert len(client.get(f"{BASE}/models/{model_id}").json()["sources"]) == 2


def test_a_very_long_non_ascii_link_can_be_saved(client: TestClient) -> None:
    url = "https://example.invalid/" + "".join(chr(0x4E00 + index) for index in range(1900))

    create(client, "Guard", source_url=url)


@pytest.mark.parametrize(
    "body",
    [{"name": "Gu\x00ard"}, {"name": "Guard", "notes": "a\x00"}],
)
def test_a_nul_character_is_refused_in_a_body(client: TestClient, body: Any) -> None:
    assert post(client, "/models", body).status_code == 422


@pytest.mark.parametrize("name", ["text", "creators", "colours", "materials", "printers"])
def test_a_nul_character_is_refused_in_a_filter(client: TestClient, name: str) -> None:
    assert client.get(f"{BASE}/models", params={name: "\x00"}).status_code == 422


def attach(
    session_factory: sessionmaker[Session], name: str, role: FileRole, content: bytes
) -> tuple[uuid.UUID, uuid.UUID]:
    with session_factory() as session, session.begin():
        model = library.create_model(session, OWNER, NewModel(name="Files"))
        stored = library.store_file(session, io.BytesIO(content))
        reference = library.attach_file(
            session, OWNER, NewModelFile(model.model_id, None, stored.id, name, role)
        )

    return reference, stored.id


def test_a_scripted_attachment_is_only_ever_downloaded(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    name = 'drawing "é" <b>.svg'
    reference, stored_id = attach(
        session_factory, name, FileRole.DOCUMENT, b"<svg><script>1</script></svg>"
    )

    response = client.get(f"{BASE}/files/{reference}/download")
    preview = client.get(f"{BASE}/files/{stored_id}/thumbnail")

    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["content-disposition"].startswith("attachment;")
    assert response.headers["content-disposition"].endswith(
        "filename*=UTF-8''" + quote("drawing _é_ <b>.svg", safe="")
    )
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in response.headers["content-security-policy"]
    assert preview.json()["code"] == "not_found"


def test_a_very_long_name_keeps_its_extension(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    reference, _ = attach(session_factory, f"{'x' * 300}\r\n.stl", FileRole.MODEL, b"solid")

    disposition = client.get(f"{BASE}/files/{reference}/download").headers["content-disposition"]

    assert disposition.endswith(".stl")
    assert len(disposition) < 500


def test_a_preview_says_whether_it_can_still_appear(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    _, stored_id = attach(session_factory, "a.stl", FileRole.MODEL, b"solid")
    url = f"{BASE}/files/{stored_id}/preview"

    assert client.get(url).json()["code"] == "preview_not_ready"

    with session_factory() as session, session.begin():
        library.record_parse_problem(session, stored_id, "Not a mesh.")

    assert client.get(url).json()["code"] == "preview_failed"

    (get_settings().derived_dir / "a.glb").write_bytes(b"glTF")

    with session_factory() as session, session.begin():
        library.record_derivative(
            session, stored_id, DerivativeKind.PREVIEW_MESH, "a.glb", "model/gltf-binary"
        )

    shown = client.get(url)
    cached = client.get(url, headers={"If-None-Match": shown.headers["etag"]})

    assert (shown.content, shown.headers["content-type"]) == (b"glTF", "model/gltf-binary")
    assert cached.status_code == 304


def test_a_simple_model_stays_simple_through_every_parts_route(client: TestClient) -> None:
    created = post(client, "/models", {"name": "Sleeve"}).json()
    model_id, part_id = created["model_id"], created["part_id"]
    post(client, f"/parts/{part_id}/revisions", {"label": "a"})
    version = client.get(f"{BASE}/models/{model_id}").json()["parts"][0]["version"]

    ordered = client.put(f"{BASE}/models/{model_id}/parts/order", json={"part_ids": [part_id]})
    changed = client.patch(f"{BASE}/parts/{part_id}", json={"version": version, "quantity": 2})
    merged = post(client, f"/parts/{part_id}/merge", {"into_part_id": part_id})
    detail = client.get(f"{BASE}/models/{model_id}").json()
    archived = client.patch(
        f"{BASE}/parts/{part_id}",
        json={"version": detail["parts"][0]["version"], "archived": True},
    )
    revision_id = detail["parts"][0]["revisions"][0]["id"]
    split = post(client, f"/parts/{part_id}/split", {"revision_ids": [revision_id], "name": "Cap"})
    unnamed_second = post(client, f"/models/{model_id}/parts", {"name": "Cap"})
    listed = client.get(f"{BASE}/models").json()["items"][0]

    assert (ordered.status_code, changed.status_code) == (200, 200)
    assert merged.status_code == 422
    assert archived.json()["code"] == "last_part"
    assert unnamed_second.json()["code"] == "name_first_part"
    assert split.json()["code"] == "name_first_part"
    assert len(client.get(f"{BASE}/models/{model_id}").json()["parts"]) == 1
    assert (detail["is_simple"], listed["is_simple"]) == (True, True)
    assert [part["name"] for part in detail["parts"]] == [None]
    assert detail["archived_parts"] == []
    assert listed["standing"]["in_use"][0]["part_name"] is None


def test_a_taken_label_and_an_unknown_revision_are_told_apart(client: TestClient) -> None:
    created = post(client, "/models", {"name": "Sleeve"}).json()
    path = f"/parts/{created['part_id']}/revisions"
    post(client, path, {"label": "a"})

    again = post(client, path, {"label": "a"})
    unknown = post(client, f"/revisions/{uuid.uuid4()}/fit", {"verdict": "failed"})

    assert (again.status_code, again.json()["code"]) == (409, "label_taken")
    assert unknown.status_code == 404
