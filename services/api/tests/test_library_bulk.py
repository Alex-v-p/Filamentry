"""One request about several models: a result per model, and one entry for all of them."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.errors import NotFoundError
from filamentry.library import service as library
from filamentry.library.contracts import LibraryQuery, NewModel
from filamentry.library.views import model_detail
from tests.test_activity_sentences_support import the_entry, written_out

pytestmark = pytest.mark.postgres

BASE = "/api/v1/library"


def add(session: Session, *names: str) -> list[UUID]:
    return [library.create_model(session, OWNER, NewModel(name)).model_id for name in names]


def test_a_model_that_is_gone_or_full_does_not_stop_the_others(session: Session) -> None:
    comb, clip, full, archived = add(session, "Comb", "Clip", "Full", "Old")
    library.bulk_tags(session, OWNER, [full], [f"tag {number}" for number in range(50)], [])
    library.set_archived(session, OWNER, archived, True)
    gone = uuid4()

    result = library.bulk_tags(session, OWNER, [comb, gone, clip, archived, full], ["desk"], [])

    refused = {one.model_id: one.refusal.code for one in result.items if one.refusal}
    assert refused == {gone: "not_found", archived: "model_archived", full: "too_many_tags"}
    assert [one.model_id for one in result.items] == [comb, gone, clip, archived, full]
    assert next(one.name for one in result.items if one.model_id == gone) is None
    assert "desk" not in {tag.tag for tag in model_detail(session, full).tags}

    assert result.changed == 2
    assert result.event_id is not None
    entry = activity.get_event(session, result.event_id)
    assert written_out(entry.sentence) == 'Added the tag "desk" to 2 models'
    assert {item.id for item in entry.items} == {comb, clip}


def test_a_tag_added_elsewhere_meanwhile_stays(session: Session) -> None:
    [comb] = add(session, "Comb")
    library.add_tag(session, OWNER, comb, "from the phone")

    library.bulk_tags(session, OWNER, [comb], ["desk"], [])

    assert [tag.tag for tag in model_detail(session, comb).tags] == ["desk", "from the phone"]


def test_what_already_is_so_is_done_without_an_entry(session: Session) -> None:
    models = add(session, "Comb", "Clip")
    first = library.bulk_favourites(session, OWNER, models, True)
    again = library.bulk_favourites(session, OWNER, models, True)

    assert (first.changed, again.changed) == (2, 0)
    assert first.event_id is not None
    assert (again.event_id, [one.refusal for one in again.items]) == (None, [None, None])


def test_tags_and_collections_count_only_the_models_that_changed(session: Session) -> None:
    comb, clip = add(session, "Comb", "Clip")
    garden = library.create_collection(session, OWNER, "Garden").id
    library.bulk_tags(session, OWNER, [comb], ["desk"], [])
    library.bulk_collections(session, OWNER, [comb], [garden], [])

    results = [
        library.bulk_tags(session, OWNER, [comb, clip], ["desk"], []),
        library.bulk_tags(session, OWNER, [comb, clip], ["desk"], []),
        library.bulk_tags(session, OWNER, [comb, clip], [], ["unknown"]),
        library.bulk_collections(session, OWNER, [comb, clip], [garden], []),
        library.bulk_collections(session, OWNER, [comb, clip], [garden], []),
    ]

    assert [result.changed for result in results] == [1, 0, 0, 1, 0]


def test_favourites_and_the_archive_of_several_models(session: Session) -> None:
    models = add(session, "Comb", "Clip")
    library.bulk_favourites(session, OWNER, models, True)
    library.bulk_archive(session, OWNER, models, True)
    library.bulk_archive(session, OWNER, [*models, *models], False)
    library.bulk_favourites(session, OWNER, models[:1], False)

    sentences = {
        action: written_out(the_entry(session, action).sentence)
        for action in (
            "models.favourited",
            "models.archived",
            "models.restored",
            "models.unfavourited",
        )
    }
    assert sentences == {
        "models.favourited": "Added 2 models to favourites",
        "models.archived": "Archived 2 models",
        "models.restored": "Put back 2 models",
        "models.unfavourited": "Removed [Comb] from favourites",
    }
    own = {written_out(one.sentence) for one in the_entry(session, "models.restored").items}
    assert own == {"You put it back"}


def test_archiving_and_undo_change_the_numbers(session: Session) -> None:
    models = add(session, "Comb", "Clip", "Hook")
    archived = library.bulk_archive(session, OWNER, models[:1], True)
    counts = library.library_counts(session)
    assert (counts.all_models, counts.archived) == (2, 1)

    assert archived.event_id is not None
    library.undo(session, OWNER, archived.event_id)

    counts = library.library_counts(session)
    assert (counts.all_models, counts.archived) == (3, 0)


def test_a_collection_that_is_gone_changes_nothing(session: Session) -> None:
    models = add(session, "Comb")
    garden = library.create_collection(session, OWNER, "Garden").id

    with pytest.raises(NotFoundError):
        library.bulk_collections(session, OWNER, models, [garden, uuid4()], [])

    in_garden = LibraryQuery(collection_ids=(garden,))
    assert library.ranked_models(session, in_garden).model_ids == ()


def test_the_answer_has_a_state_per_model_and_a_repeat_adds_no_entry(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    with session_factory.begin() as session:
        [comb] = add(session, "Comb")

    gone = str(uuid4())
    body = {"model_ids": [str(comb), gone], "add": [" desk "]}

    first, second = (
        client.post(f"{BASE}/bulk/tags", json=body, headers={"Idempotency-Key": "one-click"})
        for _ in range(2)
    )

    answer = first.json()
    assert (first.status_code, second.json()) == (200, answer)
    assert answer["changed"] == 1
    [done, refused] = answer["items"]
    assert done == {"id": str(comb), "name": "Comb", "state": "done", "problem": None}
    assert (refused["id"], refused["state"]) == (gone, "refused")
    assert (refused["problem"]["status"], refused["problem"]["code"]) == (404, "not_found")

    undone = client.post(f"{BASE}/undo/{answer['event_id']}")
    assert undone.status_code == 200
    assert client.get(f"{BASE}/models/{comb}").json()["tags"] == []

    with session_factory() as session:
        wanted = ActivityFilter(actions=("models.tagged",))
        assert activity.list_events(session, wanted, limit=5)[1] == 1


def test_names_have_a_longest_length_and_blanks_do_not_count(client: TestClient) -> None:
    created = client.post(f"{BASE}/models", json={"name": "Comb"}).json()["model_id"]
    tags = f"{BASE}/models/{created}/tags"

    assert client.post(tags, json={"tag": f" {'x' * 40} "}).status_code == 200
    assert client.post(tags, json={"tag": "x" * 41}).status_code == 422
    assert client.post(tags, json={"tag": "  "}).status_code == 422
    assert client.post(f"{BASE}/collections", json={"name": "x" * 60}).status_code == 201
    assert client.post(f"{BASE}/collections", json={"name": "y" * 61}).status_code == 422


def test_the_changes_for_one_model_are_saved_together_or_not_at_all(session: Session) -> None:
    [full, comb] = add(session, "Full", "Comb")
    tags = [f"tag {number}" for number in range(50)]
    library.bulk_tags(session, OWNER, [full], tags, [])

    # One off and two on would be 51, so the one that could be taken off stays too.
    result = library.bulk_tags(session, OWNER, [full, comb], ["desk", "cable"], ["tag 1"])

    assert [(one.model_id, one.changed) for one in result.items] == [(full, False), (comb, True)]
    assert {tag.tag for tag in model_detail(session, full).tags} == set(tags)


def test_a_change_that_adds_and_removes_says_what_was_changed(session: Session) -> None:
    models = add(session, "Comb", "Clip")
    garden = library.create_collection(session, OWNER, "Garden").id
    shed = library.create_collection(session, OWNER, "Shed").id
    library.bulk_collections(session, OWNER, models, [shed], [])
    library.bulk_tags(session, OWNER, models, ["old"], [])

    tagged = library.bulk_tags(session, OWNER, models, ["new"], ["old"])
    collected = library.bulk_collections(session, OWNER, models, [garden], [shed])

    assert tagged.event_id is not None and collected.event_id is not None
    sentences = [
        written_out(activity.get_event(session, one).sentence)
        for one in (tagged.event_id, collected.event_id)
    ]
    assert sentences == ["Changed the tags of 2 models", "Changed the collections of 2 models"]
