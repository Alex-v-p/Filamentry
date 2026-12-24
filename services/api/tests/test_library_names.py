"""Collections, tags, other names, saved searches and recent searches."""

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.errors import ChangedElsewhereError, ConflictError, NotFoundError
from filamentry.library import service as library
from filamentry.library.contracts import (
    LibraryQuery,
    NameOffer,
    NewModel,
    SuggestionOrigin,
    TagInfo,
    TagSuggestion,
)
from filamentry.library.models import RecentSearch
from filamentry.library.saved_filters import SavedFilters
from filamentry.library.views import model_detail
from tests.test_activity_sentences_support import the_entry, written_out

pytestmark = pytest.mark.postgres


def add(
    session: Session, name: str, *tags: str, collections: tuple[str, ...] = (), **more: object
) -> UUID:
    new = NewModel(name, tags=tags, collections=collections, **more)  # type: ignore[arg-type]

    return library.create_model(session, OWNER, new).model_id


def tag_named(session: Session, name: str) -> TagInfo:
    return next(tag for tag in library.list_tags(session).tags if tag.name == name)


def collections(session: Session) -> dict[str, int]:
    return {one.name: one.models for one in library.list_collections(session)}


# --- Collections --------------------------------------------------------------------------------


def test_deleting_a_collection_keeps_its_models(session: Session) -> None:
    kept = add(session, "Comb", collections=("Workshop",))
    archived = add(session, "Old comb", collections=("Workshop", "Garden"))
    library.set_archived(session, OWNER, archived, True)
    [workshop] = [one for one in library.list_collections(session) if one.name == "Workshop"]
    assert collections(session) == {"Garden": 0, "Workshop": 1}

    deleted = library.delete_collection(session, OWNER, workshop.id)

    # The message counts every model that was changed, archived ones too.
    assert deleted.models == 2
    assert collections(session) == {"Garden": 0}
    assert library.ranked_models(session, LibraryQuery()).model_ids == (kept,)
    entry = the_entry(session, "collection.deleted")
    assert written_out(entry.sentence) == "Deleted the collection [Workshop]"
    assert written_out(entry.detail) == "2 models stay."
    assert {item.id for item in entry.items} >= {kept, archived, workshop.id}


def test_a_collection_name_in_use_is_told_with_what_to_merge_into(session: Session) -> None:
    garden = library.create_collection(session, OWNER, "Garden").id
    shed = library.create_collection(session, OWNER, "Shed").id

    with pytest.raises(ConflictError) as second:
        library.create_collection(session, OWNER, " garden ")

    with pytest.raises(ConflictError) as renamed:
        library.rename_collection(session, OWNER, shed, "GARDEN", version=1)

    for refusal in (second.value, renamed.value):
        assert refusal.code == "name_taken"
        assert refusal.context == {"id": str(garden), "name": "Garden", "version": 1}

    # Only other capitals is a rename like any other.
    library.rename_collection(session, OWNER, garden, "GARDEN", version=1)

    with pytest.raises(ChangedElsewhereError):
        library.rename_collection(session, OWNER, garden, "Yard", version=1)


def test_the_collection_used_last(session: Session) -> None:
    for name in ("Garden", "Shed"):
        library.create_collection(session, OWNER, name)

    before = {one.name: one for one in library.list_collections(session)}
    library.mark_collection_opened(session, before["Garden"].id)
    after = {one.name: one for one in library.list_collections(session)}

    assert after["Garden"].last_used_at > before["Garden"].last_used_at
    assert after["Shed"] == before["Shed"]
    assert after["Garden"].version == before["Garden"].version

    with pytest.raises(NotFoundError):
        library.mark_collection_opened(session, uuid4())


# --- Tags ---------------------------------------------------------------------------------------


def test_the_first_spelling_of_a_tag_is_kept(session: Session) -> None:
    first, second = add(session, "Comb", "Cable"), add(session, "Clip", "cable")

    assert [tag.tag for tag in model_detail(session, second).tags] == ["Cable"]

    library.rename_tag(session, OWNER, tag_named(session, "Cable").id, "Cord", version=1)

    for model_id in (first, second):
        assert [tag.tag for tag in model_detail(session, model_id).tags] == ["Cord"]


def test_a_tag_without_models_stays_until_it_is_deleted(session: Session) -> None:
    comb = add(session, "Comb", "cable")
    library.remove_tag(session, OWNER, comb, "cable")
    cable = tag_named(session, "cable")
    assert cable.models == 0

    library.delete_tag(session, OWNER, cable.id)

    assert library.list_tags(session).tags == ()


def test_merging_tags_makes_one_of_doubles_and_reaches_archived_models(session: Session) -> None:
    both, archived = add(session, "Comb", "kabel", "cable"), add(session, "Old comb", "kabel")
    library.set_archived(session, OWNER, archived, True)
    kabel, cable = tag_named(session, "kabel").id, tag_named(session, "cable").id
    searched = library.create_saved_search(session, OWNER, "Kabels", SavedFilters(tag_ids=(kabel,)))

    merged = library.merge_tags(session, OWNER, kabel, cable)

    assert (merged.id, merged.models) == (cable, 2)

    for model_id in (both, archived):
        assert [tag.tag for tag in model_detail(session, model_id).tags] == ["cable"]

    [search] = library.list_saved_searches(session)
    assert (search.id, search.filters.tag_ids, search.lost_filters) == (searched.id, (cable,), [])
    entry = the_entry(session, "tag.merged")
    assert written_out(entry.sentence) == "Merged [kabel] into [cable]"


def test_a_suggestion_that_was_refused_stays_refused_after_a_rename(session: Session) -> None:
    add(session, "Clip", "cable")
    comb = add(session, "Comb")
    proposal = TagSuggestion(SuggestionOrigin.SAMPLE_AI, comb, "cable", {}, uuid4())
    library.suggest_tag(session, proposal)
    library.decide_tag(session, OWNER, proposal.proposal_id, accept=False)

    renamed = library.rename_tag(session, OWNER, tag_named(session, "cable").id, "cord", version=1)

    again = TagSuggestion(SuggestionOrigin.SAMPLE_AI, comb, "cord", {}, uuid4())
    # Only the model that has the tag was changed.
    assert renamed.models == 1
    assert not library.suggest_tag(session, again)
    decided = library.decided_suggestions(session, [proposal.proposal_id])
    assert decided[proposal.proposal_id].outcome is library.SuggestionOutcome.REJECTED


def test_a_refused_tag_stays_refused_after_a_merge(session: Session) -> None:
    add(session, "Clip", "cable", "cord")
    comb, hook = add(session, "Comb", "cable"), add(session, "Hook", "cable", "cord")
    library.remove_tag(session, OWNER, comb, "cable")
    library.remove_tag(session, OWNER, hook, "cable")

    merged = library.merge_tags(
        session, OWNER, tag_named(session, "cable").id, tag_named(session, "cord").id
    )

    assert merged.models == 1
    again = TagSuggestion(SuggestionOrigin.SAMPLE_AI, comb, "cord", {}, uuid4())
    assert not library.suggest_tag(session, again)
    # Its own answer to the other word wins.
    assert [tag.tag for tag in model_detail(session, hook).tags] == ["cord"]


def test_a_model_has_at_most_50_tags(session: Session) -> None:
    comb = add(session, "Comb", *(f"tag {number}" for number in range(50)))

    with pytest.raises(ConflictError) as refusal:
        library.add_tag(session, OWNER, comb, "one more")

    assert refusal.value.code == "too_many_tags"


# --- Other names --------------------------------------------------------------------------------


def test_other_names_one_by_one(session: Session) -> None:
    comb = add(session, "Comb", aliases=("rake", "kam"))
    archived = add(session, "Old comb", aliases=("old rake",))
    library.set_archived(session, OWNER, archived, True)

    listed, total = library.list_other_names(session, limit=24, offset=0)
    assert ([one.name for one in listed], total) == (["kam", "rake"], 2)

    kam, rake = listed
    added = library.add_other_name(session, OWNER, comb, "hark")
    library.rename_other_name(session, OWNER, rake.id, "Tines", version=rake.version)
    library.merge_other_names(session, OWNER, kam.id, added.id)

    names = [one.name for one in library.list_other_names(session, limit=24, offset=0)[0]]
    assert names == ["hark", "Tines"]
    # A name that is there already changes nothing.
    assert library.add_other_name(session, OWNER, comb, "TINES").event_id is None

    with pytest.raises(ConflictError) as refusal:
        library.rename_other_name(session, OWNER, added.id, "tines", version=1)

    assert refusal.value.code == "name_taken"


def test_a_name_goes_only_into_one_of_the_same_model(session: Session) -> None:
    add(session, "Comb", aliases=("rake",))
    add(session, "Hook", aliases=("peg",))
    peg, rake = sorted(
        library.list_other_names(session, limit=24, offset=0)[0], key=lambda one: one.name
    )

    with pytest.raises(ConflictError):
        library.merge_other_names(session, OWNER, peg.id, rake.id)


# --- Saved searches -----------------------------------------------------------------------------


def test_a_saved_search_names_a_filter_that_is_gone(session: Session) -> None:
    add(session, "Comb", "cable", collections=("Workshop",))
    cable = tag_named(session, "cable")
    library.create_saved_search(
        session, OWNER, "Cables", SavedFilters(text="comb", tag_ids=(cable.id,))
    )
    deleted = library.delete_tag(session, OWNER, cable.id)

    [search] = library.list_saved_searches(session)
    [lost] = search.lost_filters
    assert (lost.filter, lost.id, lost.name) == ("tag_ids", cable.id, "cable")

    assert deleted.event_id is not None
    library.undo(session, OWNER, deleted.event_id)
    [search] = library.list_saved_searches(session)
    assert search.lost_filters == []


def test_a_saved_search_is_only_replaced_with_its_version(session: Session) -> None:
    made = library.create_saved_search(session, OWNER, "Combs", SavedFilters(text="comb"))

    with pytest.raises(ConflictError) as refusal:
        library.create_saved_search(session, OWNER, "combs", SavedFilters(text="rake"))

    context = refusal.value.context
    assert (refusal.value.code, context["id"]) == ("name_taken", str(made.id))

    library.update_saved_search(
        session, OWNER, made.id, "Combs", SavedFilters(text="rake"), version=context["version"]
    )
    [search] = library.list_saved_searches(session)
    assert search.filters.text == "rake"

    with pytest.raises(ChangedElsewhereError):
        library.update_saved_search(
            session, OWNER, made.id, "Combs", SavedFilters(), version=context["version"]
        )

    actions = [
        entry.action
        for entry in activity.list_events(session, ActivityFilter(text="search"), limit=9)[0]
    ]
    assert actions == ["saved_search.changed", "saved_search.added"]


# --- Recent searches and "Find it faster next time?" --------------------------------------------


def test_the_last_eight_different_searches(session: Session) -> None:
    for text in ("comb", *(f"word {number}" for number in range(7)), "Comb", "new"):
        library.record_search(session, text)

    recent = [one.text for one in library.recent_searches(session)]

    assert recent == ["new", "Comb", *(f"word {number}" for number in range(6, 0, -1))]
    library.clear_recent_searches(session)
    assert library.recent_searches(session) == []


def searched_earlier(session: Session, text: str, minutes: int) -> None:
    library.record_search(session, text)
    [row] = [one for one in library.recent_searches(session) if one.text == text]
    stored = session.get_one(RecentSearch, row.id, populate_existing=True)
    stored.searched_at -= timedelta(minutes=minutes)
    session.flush()


def test_words_that_found_nothing_are_offered_as_a_name(session: Session) -> None:
    sleeve = add(session, "Sleeve", aliases=("muurdoorvoer",))
    searched_earlier(session, "cable tunnel", 2)
    library.record_search(session, "sleeve")
    assert library.name_offer(session, sleeve) is None

    library.mark_opened(session, sleeve, search_text="sleeve")
    assert library.name_offer(session, sleeve) == NameOffer(sleeve, "cable tunnel")

    library.decline_name(session, sleeve, "Cable Tunnel")
    assert library.name_offer(session, sleeve) is None


@pytest.mark.parametrize(("text", "minutes"), [("cable tunnel", 11), ("Muurdoorvoer", 2)])
def test_no_offer_long_after_or_for_a_name_it_has(
    session: Session, text: str, minutes: int
) -> None:
    sleeve = add(session, "Sleeve", aliases=("muurdoorvoer",))
    searched_earlier(session, text, minutes)
    library.record_search(session, "sleeve")
    library.mark_opened(session, sleeve, search_text="sleeve")

    assert library.name_offer(session, sleeve) is None
