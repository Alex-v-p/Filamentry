"""Tags and changes of several models: one entry, found from every model that it changed."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity.contracts import (
    APP,
    OWNER,
    ActivityOutcome,
    Actor,
    ActorType,
    UndoAvailability,
)
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, SuggestionOrigin, TagSuggestion
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_library_api import BASE, create
from tests.test_library_history_models import entries_of

pytestmark = pytest.mark.postgres


def add_model(session: Session, name: str, *tags: str, collections: tuple[str, ...] = ()) -> UUID:
    new = NewModel(name, tags=tags, collections=collections)

    return library.create_model(session, OWNER, new).model_id


def suggest(session: Session, model_id: UUID, tag: str, origin: SuggestionOrigin) -> UUID:
    proposal_id = uuid4()
    library.suggest_tag(session, TagSuggestion(origin, model_id, tag, {}, proposal_id))

    return proposal_id


def test_a_tag_is_added_and_removed_once(session: Session) -> None:
    comb = add_model(session, "Comb & Co", "cable")

    for _ in range(2):
        library.add_tag(session, OWNER, comb, 'desk "top"')

    for _ in range(2):
        library.remove_tag(session, OWNER, comb, "cable")

    library.remove_tag(session, OWNER, comb, "never there")

    removed, added, _ = entries_of(session, comb)
    under = 'Tags: cable to cable, desk "top".'
    check_entry(
        added,
        reads='Added the tag "desk "top"" to [Comb & Co]',
        under=under,
        own={comb: ('You added the tag "desk "top""', under)},
    )
    under = 'Tags: cable, desk "top" to desk "top".'
    check_entry(
        removed,
        reads='Removed the tag "cable" from [Comb & Co]',
        under=under,
        own={comb: ('You removed the tag "cable"', under)},
    )
    # Another tag changed since, not this one.
    assert added.undo.availability is UndoAvailability.POSSIBLE


def test_the_same_tag_changed_again_ends_the_undo(session: Session) -> None:
    comb = add_model(session, "Comb")
    library.add_tag(session, OWNER, comb, "Desk")
    library.set_tag_lock(session, OWNER, comb, "desk", True)
    library.set_tag_lock(session, OWNER, comb, "desk", True)

    kept, added, _ = entries_of(session, comb)
    check_entry(
        kept,
        reads='Kept the tag "Desk" of [Comb] as your own',
        own={comb: ('You kept the tag "Desk" as your own', "")},
    )
    assert added.undo.by_event_id == kept.id


def test_several_models_get_one_entry_that_names_only_what_changed(session: Session) -> None:
    comb = add_model(session, "Comb", "desk")
    clip = add_model(session, "Clip")
    hook = add_model(session, "Hook")
    tagged = add_model(session, "Sleeve", "desk", "cable")
    models = [comb, clip, hook, tagged]

    for _ in range(2):
        library.bulk_tags(session, OWNER, models, add=["desk", "cable"], remove=["unknown"])

    entry = the_entry(session, "models.tagged")
    names = written_out(entry.detail)
    assert written_out(entry.sentence) == 'Added the tags "cable" and "desk" to 3 models'
    assert all(name in names for name in ("[Comb]", "[Clip]", "[Hook]"))
    assert "Sleeve" not in names

    own = {item.id: written_out(item.sentence) for item in entry.items}
    assert own == {
        comb: 'You added the tag "cable"',
        clip: 'You added the tags "desk" and "cable"',
        hook: 'You added the tags "desk" and "cable"',
    }

    for model_id in (comb, clip, hook):
        assert entries_of(session, model_id)[0].id == entry.id

    assert len(entries_of(session, tagged)) == 1
    assert entry.target_id is None
    assert entry.changes["tags"]["from"] == {str(comb): ["desk"], str(clip): [], str(hook): []}
    assert entry.changes["tags"]["to"][str(comb)] == ["cable", "desk"]


def test_a_bulk_change_of_one_model_reads_like_a_single_one(session: Session) -> None:
    comb = add_model(session, "Comb", "desk")
    clip = add_model(session, "Clip")
    library.bulk_tags(session, OWNER, [comb, clip], add=[], remove=["desk"])

    entry = the_entry(session, "models.tagged")
    assert written_out(entry.sentence) == 'Removed the tag "desk" from [Comb]'
    assert written_out(entry.detail) == "Tags: desk to none."
    assert (entry.target_id, entry.target_label) == (comb, "Comb")
    assert entry.changes == {"tags": {"from": ["desk"], "to": []}}
    assert len(entries_of(session, clip)) == 1


def test_a_bulk_change_that_changes_nothing_writes_nothing(session: Session) -> None:
    comb = add_model(session, "Comb", "desk", collections=("Garden",))
    [garden] = [one.id for one in library.list_collections(session)]

    library.bulk_tags(session, OWNER, [comb], add=["DESK"], remove=["cable"])
    library.bulk_tags(session, OWNER, [comb], add=["new"], remove=["new"])
    library.bulk_collections(session, OWNER, [comb], add=[garden], remove=[])

    assert len(entries_of(session, comb)) == 1


def test_collections_of_several_models(session: Session) -> None:
    comb = add_model(session, "Comb")
    clip = add_model(session, "Clip")
    known = add_model(session, "Hook", collections=("Garden",))
    [garden_id] = [one.id for one in library.list_collections(session)]

    library.bulk_collections(session, OWNER, [comb, clip, known], add=[garden_id], remove=[])

    entry = the_entry(session, "models.collected")
    assert written_out(entry.sentence) == "Added 2 models to [Garden]"
    assert entry.changes["collections"] == {
        "from": {str(comb): [], str(clip): []},
        "to": {str(comb): ["Garden"], str(clip): ["Garden"]},
    }
    assert entries_of(session, comb)[0].id == entries_of(session, clip)[0].id == entry.id
    assert len(entries_of(session, known)) == 1

    garden = next(item for item in entry.items if item.kind == "collection")
    assert entries_of(session, garden.id)[0].id == entry.id
    assert {written_out(item.sentence) for item in entry.items if item.kind == "model"} == {
        "You added it to [Garden]"
    }

    library.bulk_collections(session, OWNER, [comb], add=[], remove=[garden_id])

    newest = entries_of(session, comb)[0]
    assert written_out(newest.sentence) == "Removed [Comb] from [Garden]"
    assert newest.target_id == comb
    assert newest.changes == {"collections": {"from": ["Garden"], "to": []}}
    # One of its two models changed since, so the whole entry can't be undone.
    assert entries_of(session, clip)[0].undo.by_event_id == newest.id


def test_a_suggestion_from_a_rule_and_its_answer(session: Session) -> None:
    comb = add_model(session, "Comb")
    rule = SuggestionOrigin.RULE
    library.decide_tag(session, OWNER, suggest(session, comb, "small", rule), accept=True)
    turned_down = suggest(session, comb, "petg", rule)

    for _ in range(2):
        library.decide_tag(session, OWNER, turned_down, accept=False)

    rejected, waiting, accepted, suggested, _ = entries_of(session, comb)
    under = "From a fixed rule, without AI."
    check_entry(
        suggested,
        reads="Suggested the tag ?small? for [Comb]",
        under=under,
        own={comb: ("Filamentry suggested the tag ?small?", under)},
    )
    assert (waiting.outcome, waiting.actor_type) == (ActivityOutcome.PROPOSED, APP.type)
    assert written_out(accepted.sentence) == "Accepted #small# for [Comb]"
    under = "Petg won't be suggested again for this model."
    check_entry(
        rejected,
        reads="Rejected ?petg? for [Comb]",
        under=under,
        own={comb: ("You rejected ?petg?", under)},
    )
    assert rejected.outcome is ActivityOutcome.REJECTED


@pytest.mark.parametrize(
    ("own_tag", "suggested"), [("wallmount", "wall mount"), ("Wall Mount", "Wall Mount")]
)
def test_accepting_a_rules_tag_that_is_there_adds_nothing(
    session: Session, own_tag: str, suggested: str
) -> None:
    """Other capitals are the same tag, which then only has the spelling of the owner."""
    clip = add_model(session, "Clip")
    proposal_id = suggest(session, clip, "wall mount", SuggestionOrigin.RULE)
    library.add_tag(session, OWNER, clip, own_tag)

    for _ in range(2):
        library.decide_tag(session, OWNER, proposal_id, accept=True)

    # There is nothing of this suggestion on the model to take away.
    library.decide_tag(session, OWNER, proposal_id, accept=False)

    accepted, *earlier = entries_of(session, clip)
    under = f'It already had the tag "{own_tag}".'
    check_entry(
        accepted,
        reads=f"Accepted #{suggested}# for [Clip]",
        under=under,
        own={clip: (f"You accepted #{suggested}#", under)},
    )
    assert accepted.undo.reason == "not_offered"
    assert "tag.accepted" not in {entry.action for entry in earlier}
    # Adding the tag by hand is still the last change of it.
    assert earlier[0].undo.availability is UndoAvailability.POSSIBLE
    assert library.model_context(session, clip).tags == (own_tag,)


def test_removing_a_tag_that_was_only_suggested_rejects_it(session: Session) -> None:
    comb = add_model(session, "Comb")
    suggest(session, comb, "small", SuggestionOrigin.RULE)
    library.bulk_tags(session, OWNER, [comb], add=[], remove=["small"])

    newest, *_ = entries_of(session, comb)
    assert newest.action == "tag.rejected"
    assert len(entries_of(session, comb)) == 3


def test_what_ai_suggests_is_written_down_by_the_ai_module_only(session: Session) -> None:
    comb = add_model(session, "Comb")
    ai = SuggestionOrigin.AI
    robot = Actor(ActorType.AI, "tagger")
    library.decide_tag(session, robot, suggest(session, comb, "desk", ai), accept=True)
    library.decide_tag(session, OWNER, suggest(session, comb, "cable", ai), accept=True)
    library.decide_tag(session, OWNER, suggest(session, comb, "tools", ai), accept=False)

    assert len(entries_of(session, comb)) == 1


def test_a_decision_past_the_ai_module_is_still_written_down(
    client: TestClient, session: Session
) -> None:
    comb = UUID(create(client, "Comb"))
    proposal_id = suggest(session, comb, "desk", SuggestionOrigin.AI)
    session.commit()

    client.post(f"{BASE}/tag-proposals/{proposal_id}/decision", json={"accept": True})

    session.rollback()
    entry = entries_of(session, comb)[0]
    assert written_out(entry.sentence) == "Accepted #desk# for [Comb]"
    assert entry.ai is not None
    assert entry.ai["proposal_id"] == str(proposal_id)
