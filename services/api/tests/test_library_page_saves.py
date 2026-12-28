"""What the page of one model saves besides fit and size, over HTTP."""

import socket
from io import BytesIO
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, SuggestionOrigin, TagSuggestion
from filamentry.library.models import FileHold, ModelFile, RemovedFile
from filamentry.library.pictures import _drawn_anew
from tests.test_library_page_support import Sleeve, entry_count

pytestmark = pytest.mark.postgres

BASE = "/api/v1/library"
LINK = "https://example.invalid/sleeve"


@pytest.fixture
def saved(session_factory: sessionmaker[Session]) -> Sleeve:
    """Its session is closed: only the IDs can be used."""
    with unit_of_work(session_factory) as session:
        return Sleeve(session, "a", "b")


def head(client: TestClient, model_id: object) -> dict[str, Any]:
    response = client.get(f"/api/v1/catalogue/models/{model_id}/page")
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()["model"]

    return found


def form(model: dict[str, Any], **changed: object) -> dict[str, Any]:
    """The form "Edit" as it opens, with these fields changed."""
    return {
        "basis": model["basis"],
        "name": model["name"],
        "description": model["description"],
        "creator": model["creator"],
        "licence": model["licence"],
        "notes": model["notes"],
        "other_names": model["other_names"],
        "collections": [one["name"] for one in model["collections"]],
        "tags": [one["tag"] for one in model["tags"] if one["state"] != "suggested"],
        "link": model["links"][0]["url"] if model["links"] else None,
        **changed,
    }


# --- Edit ---------------------------------------------------------------------------------------


def test_edit_is_one_save_with_one_undo(client: TestClient, saved: Sleeve) -> None:
    before = head(client, saved.id)
    body = form(
        before,
        name="Split sleeve",
        description="For the wall",
        creator="Noordwerk",
        other_names=["muurdoorvoer"],
        collections=["Apartment"],
        tags=["PETG"],
        link=LINK,
    )

    done = client.put(f"{BASE}/models/{saved.id}/details", json=body)
    after = head(client, saved.id)

    assert done.status_code == 200, done.text
    assert (after["name"], after["creator"]) == ("Split sleeve", "Noordwerk")
    assert [one["url"] for one in after["links"]] == [LINK]
    assert [one["tag"] for one in after["tags"]] == ["PETG"]

    undone = client.post(f"{BASE}/undo/{done.json()['event_id']}", json={})
    assert undone.status_code == 200, undone.text
    assert form(head(client, saved.id)) == form(before)


def test_a_second_device_gets_the_present_values_and_overwrites_nothing(
    client: TestClient, saved: Sleeve
) -> None:
    """C17: also when only a tag was added there, which leaves the version of the model alone."""
    phone = head(client, saved.id)
    client.post(f"{BASE}/models/{saved.id}/tags", json={"tag": "desk"})

    refused = client.put(f"{BASE}/models/{saved.id}/details", json=form(phone, notes="Mine"))

    problem = refused.json()
    assert (refused.status_code, problem["code"]) == (409, "changed_elsewhere")
    assert problem["context"]["current"]["tags"] == ["desk"]
    now = head(client, saved.id)
    assert (now["notes"], [one["tag"] for one in now["tags"]]) == (None, ["desk"])

    # "Save these" sends the form again, with what is there now as its starting point.
    again = form(phone, notes="Mine", tags=["desk"], basis=problem["context"]["basis"])
    assert client.put(f"{BASE}/models/{saved.id}/details", json=again).status_code == 200
    assert head(client, saved.id)["notes"] == "Mine"


def test_a_star_doesnt_make_the_form_stale(client: TestClient, saved: Sleeve) -> None:
    model = head(client, saved.id)
    client.put(f"{BASE}/models/{saved.id}/favourite", json={"favourite": True})

    done = client.put(f"{BASE}/models/{saved.id}/details", json=form(model, notes="Mine"))

    assert done.status_code == 200


def test_one_wrong_field_saves_nothing(client: TestClient, saved: Sleeve) -> None:
    model = head(client, saved.id)
    body = form(model, name="Other", description="x" * 501)

    refused = client.put(f"{BASE}/models/{saved.id}/details", json=body)

    assert refused.status_code == 422
    assert [one["field"] for one in refused.json()["errors"]] == ["description"]
    assert head(client, saved.id) == model


def test_a_longer_text_from_before_can_stay(
    client: TestClient, session_factory: sessionmaker[Session], saved: Sleeve
) -> None:
    with unit_of_work(session_factory) as session:
        library.set_description(session, OWNER, saved.id, "x" * 900, based_on=None)

    body = form(head(client, saved.id), notes="Mine")

    assert client.put(f"{BASE}/models/{saved.id}/details", json=body).status_code == 200


def test_an_emptied_link_is_removed_and_several_are_left_alone(
    client: TestClient, saved: Sleeve
) -> None:
    client.post(f"{BASE}/models/{saved.id}/sources", json={"url": LINK})
    emptied = form(head(client, saved.id), link="")
    assert client.put(f"{BASE}/models/{saved.id}/details", json=emptied).status_code == 200
    assert head(client, saved.id)["links"] == []

    for number in (1, 2):
        client.post(f"{BASE}/models/{saved.id}/sources", json={"url": f"{LINK}/{number}"})

    body = form(head(client, saved.id), notes="Mine")
    refused = client.put(f"{BASE}/models/{saved.id}/details", json=body)
    assert (refused.status_code, refused.json()["code"]) == (409, "several_links")

    del body["link"]
    assert client.put(f"{BASE}/models/{saved.id}/details", json=body).status_code == 200
    assert len(head(client, saved.id)["links"]) == 2


def test_an_edited_description_is_no_longer_from_ai(
    client: TestClient, session_factory: sessionmaker[Session], saved: Sleeve
) -> None:
    proposal_id = uuid4()

    with unit_of_work(session_factory) as session:
        library.set_description(
            session, OWNER, saved.id, "By AI", based_on=None, proposal_id=proposal_id
        )

    model = head(client, saved.id)
    assert model["description_origin"]["proposal_id"] == str(proposal_id)
    assert model["description_origin"]["is_out_of_date"] is False

    client.post(f"{BASE}/parts/{saved.part_id}/revisions", json={"label": "c"})
    model = head(client, saved.id)
    assert model["description_origin"]["is_out_of_date"] is True

    client.put(f"{BASE}/models/{saved.id}/details", json=form(model, description="By me"))
    assert head(client, saved.id)["description_origin"] is None


# --- Links --------------------------------------------------------------------------------------


def test_a_link_is_marked_and_never_opened(
    client: TestClient, saved: Sleeve, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C27: with every other address refused, everything about a link still works."""
    asked: list[object] = []
    monkeypatch.setattr(socket, "getaddrinfo", lambda *address, **_: asked.append(address))
    body = {"url": LINK, "version_text": "v2"}
    link_id = client.post(f"{BASE}/models/{saved.id}/sources", json=body).json()["id"]

    marked = client.put(f"{BASE}/sources/{link_id}/working", json={"is_working": False})

    [link] = head(client, saved.id)["links"]
    assert marked.status_code == 200
    assert link["version_text"] == "v2"
    assert link["not_working_since"] is not None

    # Nobody knows yet whether another address works.
    client.put(f"{BASE}/sources/{link_id}", json={"url": f"{LINK}/new", "version_text": "v3"})
    [link] = head(client, saved.id)["links"]
    assert (link["version_text"], link["not_working_since"]) == ("v3", None)
    assert asked == []


# --- Tags ---------------------------------------------------------------------------------------


def _suggest(session: Session, model_id: object, tag: str) -> bool:
    return library.suggest_tag(
        session,
        TagSuggestion(SuggestionOrigin.RULE, model_id, tag, {}, uuid4()),  # type: ignore[arg-type]
    )


def test_a_rejected_tag_and_own_tags_only_stop_suggestions(session: Session) -> None:
    """C11."""
    sleeve = Sleeve(session, "a")
    assert _suggest(session, sleeve.id, "cable management")
    library.remove_tag(session, OWNER, sleeve.id, "cable management")
    assert not _suggest(session, sleeve.id, "cable management")

    assert _suggest(session, sleeve.id, "PETG")
    library.set_own_tags_only(session, OWNER, sleeve.id, True)
    assert not _suggest(session, sleeve.id, "wall")
    assert sleeve.page.model.tags == []

    library.set_own_tags_only(session, OWNER, sleeve.id, False)
    assert [one.tag for one in sleeve.page.model.tags] == ["PETG"]


def test_a_tag_from_a_suggestion_can_become_ones_own(session: Session) -> None:
    sleeve = Sleeve(session, "a")
    proposal_id = uuid4()
    suggestion = TagSuggestion(SuggestionOrigin.AI, sleeve.id, "wall", {}, proposal_id)
    library.suggest_tag(session, suggestion)
    library.decide_tag(session, OWNER, proposal_id, accept=True)

    library.keep_tag(session, OWNER, sleeve.id, "Wall")
    entries = entry_count(session)
    library.keep_tag(session, OWNER, sleeve.id, "wall")

    [tag] = sleeve.page.model.tags
    assert (tag.state, tag.proposal_id, tag.origin) == ("manual", None, None)
    assert entry_count(session) == entries


# --- Related ------------------------------------------------------------------------------------


def test_two_models_are_linked_on_both_sides(session: Session) -> None:
    sleeve, other = Sleeve(session, "a"), Sleeve(session, "1", name="First try")

    library.answer_related(session, OWNER, sleeve.id, other.id, "linked")  # type: ignore[arg-type]
    entries = entry_count(session)
    # The same pair from the other side.
    library.answer_related(session, OWNER, other.id, sleeve.id, "linked")  # type: ignore[arg-type]

    assert [one.model_id for one in sleeve.page.model.related] == [other.id]
    assert [one.model_id for one in other.page.model.related] == [sleeve.id]
    assert entry_count(session) == entries

    library.answer_related(session, OWNER, other.id, sleeve.id, "not_related")  # type: ignore[arg-type]
    assert sleeve.page.model.related == []
    assert library.answered_pairs(session, sleeve.id) == {other.id: "not_related"}

    with pytest.raises(InvalidInputError):
        library.answer_related(session, OWNER, other.id, other.id, "linked")  # type: ignore[arg-type]


def test_a_related_model_can_be_deleted_for_good(session: Session) -> None:
    sleeve, other = Sleeve(session, "a"), Sleeve(session, "1", name="First try")
    library.answer_related(session, OWNER, sleeve.id, other.id, "linked")  # type: ignore[arg-type]
    other.attach("1", "try.stl", watched_path="try.stl")
    library.remove_file(session, session.scalars(select(ModelFile.id)).one())
    library.set_archived(session, OWNER, other.id, True)

    library.delete_model(session, OWNER, other.id)

    assert sleeve.page.model.related == []
    assert session.scalars(select(FileHold)).all() == []


# --- Files --------------------------------------------------------------------------------------


def test_only_the_name_of_an_uploaded_file_changes(session: Session) -> None:
    sleeve = Sleeve(session, "a")
    file_id = sleeve.attach("a", "sleeve.gcode.3mf")
    watched = sleeve.attach("a", "sleeve.stl", watched_path="apartment/sleeve.stl")

    library.rename_file(session, OWNER, file_id, "split-sleeve.gcode.3mf")
    assert session.get_one(ModelFile, file_id).display_name == "split-sleeve.gcode.3mf"

    for name in ("sleeve/a.gcode.3mf", "sleeve\\a.gcode.3mf", "sleeve.3mf", "x" * 130 + ".3mf"):
        with pytest.raises(InvalidInputError):
            library.rename_file(session, OWNER, file_id, name)

    with pytest.raises(ConflictError) as refused:
        library.rename_file(session, OWNER, watched, "other.stl")

    assert refused.value.code == "in_watched_folder"


def test_a_forgotten_file_can_be_put_back_and_its_bytes_wait(session: Session) -> None:
    sleeve = Sleeve(session, "a")
    file_id = sleeve.attach("a", "sleeve.stl", (1, 2, 3), watched_path="sleeve.stl")
    before = library.files_of_page(session, sleeve.id)

    removed = library.remove_file(session, file_id)
    session.flush()
    held = session.scalars(select(FileHold.stored_file_id)).all()

    assert removed.can_be_restored
    assert library.files_of_page(session, sleeve.id) == []
    assert held == [removed.stored_file_id]

    library.restore_file(session, file_id)
    library.restore_file(session, file_id)

    assert library.files_of_page(session, sleeve.id) == before
    assert session.scalars(select(FileHold)).all() == []
    assert session.scalars(select(RemovedFile)).all() == []


def test_an_uploaded_file_is_gone_for_good(session: Session) -> None:
    sleeve = Sleeve(session, "a")

    removed = library.remove_file(session, sleeve.attach("a", "sleeve.stl"))
    session.flush()

    assert not removed.can_be_restored
    assert session.scalars(select(FileHold)).all() == []


# --- Pictures -----------------------------------------------------------------------------------


def _photo(kind: str) -> bytes:
    image = Image.new("RGB", (3000, 1500), "orange")
    exif = image.getexif()
    exif[0x010E] = "SECRET PLACE"
    exif[0x0112] = 6  # stored on its side
    target = BytesIO()
    image.save(target, kind, exif=exif)

    return target.getvalue()


@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
def test_a_photo_is_drawn_anew(
    client: TestClient, session_factory: sessionmaker[Session], saved: Sleeve, kind: str
) -> None:
    with unit_of_work(session_factory) as session:
        saved.session = session
        # The content decides, not the name.
        file_id = saved.attach(None, "photo.bin", content=_photo(kind), role=FileRole.IMAGE)

    large = client.get(f"{BASE}/files/{file_id}/picture")
    small = client.get(f"{BASE}/files/{file_id}/picture", params={"small": True})
    seen = {"If-None-Match": large.headers["etag"]}

    assert large.headers["content-type"] == "image/webp"
    assert "sandbox" in large.headers["content-security-policy"]
    assert b"SECRET" not in large.content
    assert Image.open(BytesIO(large.content)).size == (1200, 2400)
    assert Image.open(BytesIO(small.content)).size == (240, 480)
    assert client.get(f"{BASE}/files/{file_id}/picture", headers=seen).status_code == 304


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P", "L", "1", "CMYK"])
def test_every_kind_of_picture_can_be_drawn(mode: str) -> None:
    half_transparent = (255, 165, 0, 128)
    image = Image.new("RGBA", (3000, 1500), half_transparent).convert(mode)

    drawn = Image.open(BytesIO(_drawn_anew(image, 480)))

    assert drawn.size == (480, 240)
    assert (drawn.mode == "RGBA") == (mode in {"RGBA", "LA"})


def test_a_picture_that_claims_to_be_huge_is_never_read(
    client: TestClient, session_factory: sessionmaker[Session], saved: Sleeve
) -> None:
    huge = BytesIO()
    Image.new("1", (8000, 6400)).save(huge, "PNG")

    with unit_of_work(session_factory) as session:
        saved.session = session
        file_id = saved.attach(None, "huge.png", content=huge.getvalue(), role=FileRole.IMAGE)

    refused = client.get(f"{BASE}/files/{file_id}/picture")

    assert (refused.status_code, refused.json()["code"]) == (404, "no_picture")


@pytest.mark.parametrize(
    "content",
    [
        b"<svg xmlns='http://www.w3.org/2000/svg'/>",
        b"solid",
        _photo("JPEG")[:400],
        b"\x00\x00\x00\x14ftypheic\x00\x00\x00\x00mif1",
    ],
)
def test_any_other_file_is_no_picture(
    client: TestClient, session_factory: sessionmaker[Session], saved: Sleeve, content: bytes
) -> None:
    with unit_of_work(session_factory) as session:
        saved.session = session
        file_id = saved.attach(None, "photo.jpg", content=content, role=FileRole.IMAGE)

    refused = client.get(f"{BASE}/files/{file_id}/picture")

    assert (refused.status_code, refused.json()["code"]) == (404, "no_picture")
