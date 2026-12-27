"""A stored entry keeps its finished text, whatever happens to its items or to the code."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, get_args
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import sentences, service, stored
from filamentry.activity.contracts import (
    OWNER,
    ActivityEvent,
    LinkedItem,
    SentencePart,
    SuggestedTagPart,
    UndoRule,
)
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError
from filamentry.core.ids import new_id
from filamentry.main import create_app
from tests.test_activity_sentences_support import check_entry, the_entry, written_out

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]

ENCLOSURE = LinkedItem("model", new_id(), "NAS enclosure")
WHITE = LinkedItem(
    "spool",
    new_id(),
    "White",
    code="W-02",
    sentence="You reserved 565 g",
    detail=t"For six plates of {ENCLOSURE}",
)
PLAN = new_id()

RESERVED = ActivityEvent(
    OWNER,
    "plan.accepted",
    "plan",
    PLAN,
    target_label="NAS enclosure",
    sentence=t"Accepted the plan for {ENCLOSURE}",
    detail=t"Reserved 565 g {WHITE}.",
    undo=UndoRule(possible=True),
)


def _record(factory: Factory, event: ActivityEvent) -> UUID:
    with unit_of_work(factory) as session:
        return service.record(session, event)


def _undo(factory: Factory, event_id: UUID, **words: Any) -> UUID:
    with unit_of_work(factory) as session:
        text = service.undo_text(session, event_id, **words)
        return service.record(
            session,
            ActivityEvent(
                OWNER,
                "plan.undone",
                "plan",
                PLAN,
                sentence=text.sentence,
                detail=text.detail,
                undoes_event_id=event_id,
            ),
        )


def _read(client: TestClient, event_id: UUID) -> dict[str, Any]:
    entry: dict[str, Any] = client.get(f"/api/v1/activity/{event_id}").json()["event"]

    return entry


def test_the_entry_and_each_item_have_their_own_words(session: Session) -> None:
    service.record(session, RESERVED)

    check_entry(
        the_entry(session, "plan.accepted"),
        reads="Accepted the plan for [NAS enclosure]",
        under="Reserved 565 g [White W-02].",
        linked={PLAN, ENCLOSURE.id, WHITE.id},
        own={WHITE.id: ("You reserved 565 g", "For six plates of [NAS enclosure]")},
    )


def test_an_item_is_linked_from_the_own_words_of_another_item(session: Session) -> None:
    event = ActivityEvent(OWNER, "plan.accepted", "plan", PLAN, sentence="Yes", items=(WHITE,))
    service.record(session, event)

    assert ENCLOSURE.id in {item.id for item in the_entry(session, "plan.accepted").items}


def test_an_item_given_twice_keeps_its_own_words_and_facts(session: Session) -> None:
    bare = LinkedItem("spool", WHITE.id, "White", code="W-02")
    with_facts = replace(bare, facts={"grams": "565.00"})
    event = ActivityEvent(
        OWNER,
        "plan.accepted",
        "plan",
        PLAN,
        sentence=t"Reserved {bare}",
        detail=t"{WHITE}, {with_facts}, {replace(WHITE)}",
    )
    service.record(session, event)
    entry = the_entry(session, "plan.accepted")

    check_entry(
        entry,
        reads="Reserved [White W-02]",
        under="[White W-02], [White W-02], [White W-02]",
        linked={PLAN, ENCLOSURE.id, WHITE.id},
        own={WHITE.id: ("You reserved 565 g", "For six plates of [NAS enclosure]")},
    )
    assert [item.facts for item in entry.items if item.id == WHITE.id] == [{"grams": "565.00"}]


@pytest.mark.parametrize(
    "different", [{"sentence": "You used 1 g"}, {"detail": t"For {WHITE}"}, {"facts": {"g": "2"}}]
)
def test_an_item_given_twice_with_different_words_or_facts_is_refused(
    session: Session, different: dict[str, Any]
) -> None:
    first = replace(WHITE, facts={"g": "1"})
    items = (first, replace(first, **different))

    with pytest.raises(ValueError):
        service.record(
            session,
            ActivityEvent(OWNER, "plan.accepted", "plan", PLAN, sentence="Yes", items=items),
        )


def test_the_response_schema_requires_every_field_of_a_part() -> None:
    schemas = create_app().openapi()["components"]["schemas"]

    for part in get_args(SentencePart):
        schema = schemas[part.__name__]
        assert set(schema["required"]) == set(schema["properties"])


def test_the_api_gives_the_typed_parts(client: TestClient, session_factory: Factory) -> None:
    # The names of things that don't exist (any more) are plain text, so this one does.
    created = client.post("/api/v1/library/models", json={"name": "NAS enclosure"}).json()
    enclosure = LinkedItem("model", UUID(created["model_id"]), "NAS enclosure")
    tags = [SuggestedTagPart("cable"), SuggestedTagPart("<desk>")]
    event = ActivityEvent(
        OWNER, "attempt.logged", "model", enclosure.id, sentence=t"Tags {tags} for {enclosure}"
    )

    entry = _read(client, _record(session_factory, event))

    assert entry["sentence"] == [
        {"type": "text", "text": "Tags "},
        {"type": "suggested_tag", "text": "cable"},
        {"type": "text", "text": " "},
        {"type": "suggested_tag", "text": "<desk>"},
        {"type": "text", "text": " for "},
        {
            "type": "link",
            "kind": "model",
            "id": str(enclosure.id),
            "name": "NAS enclosure",
            "code": None,
        },
    ]
    assert entry["detail"] == []


def test_an_entry_reads_the_same_after_its_model_and_spool_are_renamed(
    client: TestClient, session_factory: Factory
) -> None:
    model_id = client.post("/api/v1/library/models", json={"name": "Comb"}).json()["model_id"]
    model_path = f"/api/v1/library/models/{model_id}"
    fields = {"label": "White", "material": "PETG"}
    spool = client.post("/api/v1/spools", json=fields).json()
    model_item = LinkedItem("model", UUID(model_id), "Comb")
    spool_item = LinkedItem("spool", UUID(spool["id"]), "White", code=spool["code"])
    event = ActivityEvent(
        OWNER,
        "attempt.logged",
        "model",
        model_item.id,
        sentence=t"Logged a print of {model_item}",
        detail=t"Good. 22 g of {spool_item}.",
    )
    recorded = _record(session_factory, event)
    before = _read(client, recorded)

    unchanged = ("description", "creator", "origin", "licence", "attribution", "notes")
    model = client.get(model_path).json()
    renamed_model = client.patch(
        model_path,
        json={
            **{name: model[name] for name in unchanged},
            "version": model["version"],
            "name": "Cable comb",
            "aliases": [],
            "collections": [],
        },
    )
    renamed_spool = client.put(
        f"/api/v1/spools/{spool['id']}",
        json={**fields, "label": "Snow", "version": spool["version"]},
    )

    assert (renamed_model.status_code, renamed_spool.status_code) == (200, 200)
    assert (renamed_model.json()["name"], renamed_spool.json()["label"]) == ("Cable comb", "Snow")
    assert _read(client, recorded) == before
    assert before["summary"] == f"Logged a print of Comb\nGood. 22 g of White {spool['code']}."


def test_an_entry_reads_the_same_after_the_wording_in_the_code_changes(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    wordings = {"accepted": lambda model: t"Accepted the plan for {model}"}

    def record() -> UUID:
        return _record(
            session_factory,
            ActivityEvent(
                OWNER, "plan.accepted", "plan", PLAN, sentence=wordings["accepted"](ENCLOSURE)
            ),
        )

    recorded = record()
    before = _read(client, recorded)

    monkeypatch.setitem(wordings, "accepted", lambda model: t"Said yes to {model}")
    after_the_change = _read(client, record())

    assert after_the_change["sentence"] != before["sentence"]

    # Nothing that makes text is used for reading either.
    for module, maker in ((stored, "write"), (sentences, "write")):
        monkeypatch.setattr(module, maker, None)

    assert _read(client, recorded) == before


def test_a_summary_is_stored_as_one_plain_part(session: Session) -> None:
    summary = "Weighed “White” {W-02}: <584 g>."
    service.record(session, ActivityEvent(OWNER, "spool.weighed", "spool", WHITE.id, summary))

    entry = the_entry(session, "spool.weighed")

    assert (written_out(entry.sentence), len(entry.sentence)) == (summary, 1)
    assert (entry.detail, entry.summary) == ((), summary)


@pytest.mark.parametrize(
    ("words", "found"),
    [("plan for nas", 1), ("565 g white w-02", 1), ("suggested_tag", 0), ("link", 0)],
)
def test_search_reads_the_sentence_and_the_line_under_it(
    client: TestClient, session_factory: Factory, words: str, found: int
) -> None:
    _record(session_factory, RESERVED)

    assert client.get("/api/v1/activity", params={"q": words}).json()["total"] == found


def test_a_target_spool_must_be_linked_with_its_code(session: Session) -> None:
    with pytest.raises(ValueError):
        service.record(
            session, ActivityEvent(OWNER, "spool.weighed", "spool", WHITE.id, sentence="Weighed it")
        )


def test_written_at_is_the_real_clock_whatever_time_the_caller_gives(session: Session) -> None:
    began = datetime(2026, 1, 15, 17, tzinfo=UTC)
    before = utc_now()
    event = ActivityEvent(
        OWNER, "plan.accepted", "plan", PLAN, sentence="Accepted a plan", occurred_at=began
    )
    service.record(session, event)

    entry = the_entry(session, "plan.accepted")

    assert entry.occurred_at == began
    assert before <= entry.recorded_at <= utc_now()


def test_undoing_and_putting_back_have_their_own_sentences(session_factory: Factory) -> None:
    accepted = _record(session_factory, RESERVED)
    undone = _undo(session_factory, accepted, change="1,209 g to 644 g.")
    put_back = _undo(session_factory, undone)
    undone_again = _undo(session_factory, put_back, thing=t"the plan for {ENCLOSURE}")

    with session_factory() as session:
        entries = [
            service.get_event(session, event_id) for event_id in (undone, put_back, undone_again)
        ]
        undone_at = sentences.moment(service.get_event(session, accepted).occurred_at)

    assert [written_out(entry.sentence) for entry in entries] == [
        "Undid: Accepted the plan for [NAS enclosure]",
        "Put back: Accepted the plan for [NAS enclosure]",
        "Undid the plan for [NAS enclosure]",
    ]
    assert written_out(entries[0].detail) == (f"1,209 g to 644 g. Undoes the entry of {undone_at}.")

    # Found under everything the first entry belongs to, without the words that no longer fit.
    for entry in entries:
        assert {PLAN, ENCLOSURE.id, WHITE.id} <= {item.id for item in entry.items}
        assert not any(item.sentence or item.detail for item in entry.items)


def test_there_are_no_words_for_an_undo_that_is_refused(session_factory: Factory) -> None:
    accepted = _record(session_factory, RESERVED)
    _undo(session_factory, accepted)

    with pytest.raises(ConflictError), session_factory() as session:
        service.undo_text(session, accepted)
