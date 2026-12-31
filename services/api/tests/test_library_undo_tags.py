"""An undo after something related changed: every tag on a model stays in the list of tags."""

from collections.abc import Callable
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, UndoAvailability
from filamentry.core.errors import ConflictError
from filamentry.library import service as library
from filamentry.library.contracts import (
    LibraryQuery,
    NewModel,
    SuggestionOrigin,
    TagSuggestion,
)
from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.models import Tag, TagName

pytestmark = pytest.mark.postgres


def add(session: Session, name: str, *tags: str) -> UUID:
    return library.create_model(session, OWNER, NewModel(name, tags=tags)).model_id


def tag_id(session: Session, name: str) -> UUID:
    return next(tag.id for tag in library.list_tags(session).tags if tag.name == name)


def rename(session: Session, old: str, new: str) -> UUID:
    event_id = library.rename_tag(session, OWNER, tag_id(session, old), new, version=1).event_id
    assert event_id is not None

    return event_id


def listed(session: Session) -> set[str]:
    """The names in the list of tags, after checking that it has every tag on a model."""
    names = {tag.name for tag in library.list_tags(session).tags}
    on_models = set(
        session.scalars(select(Tag.key).where(Tag.state.in_(VISIBLE_TAG_STATES)).distinct())
    )
    assert on_models <= set(session.scalars(select(TagName.key)))

    return names


def refuse(session: Session, event_id: UUID) -> None:
    with pytest.raises(ConflictError) as refusal:
        library.undo(session, OWNER, event_id)

    assert refusal.value.code == "cannot_be_undone"
    assert refusal.value.context["reason"] == "changed_since"


def is_possible(session: Session, event_id: UUID) -> bool:
    return activity.get_event(session, event_id).undo.availability is UndoAvailability.POSSIBLE


def _type_it(session: Session, model_id: UUID) -> None:
    library.add_tag(session, OWNER, model_id, "kabel")


def _accept_it(session: Session, model_id: UUID) -> None:
    # The AI module writes the history about this, so the library's own entries don't tell.
    proposal = TagSuggestion(SuggestionOrigin.AI, model_id, "kabel", {}, uuid4())
    library.suggest_tag(session, proposal)
    library.decide_tag(session, OWNER, proposal.proposal_id, accept=True)


@pytest.mark.parametrize("give_tag", [_type_it, _accept_it])
def test_a_rename_stays_when_another_model_got_the_new_name(
    session: Session, give_tag: Callable[[Session, UUID], None]
) -> None:
    add(session, "Comb", "cable")
    clip = add(session, "Clip")
    renamed = rename(session, "cable", "kabel")
    give_tag(session, clip)

    refuse(session, renamed)

    assert listed(session) == {"kabel"}


def test_a_rename_is_not_put_back_when_the_old_name_was_used(session: Session) -> None:
    add(session, "Comb", "cable")
    clip = add(session, "Clip")
    undone = library.undo(session, OWNER, rename(session, "cable", "kabel"))
    library.add_tag(session, OWNER, clip, "cable")

    refuse(session, undone)

    assert listed(session) == {"cable"}


def test_a_suggestion_of_the_new_name_does_not_stand_in_the_way(session: Session) -> None:
    add(session, "Comb", "cable")
    clip = add(session, "Clip")
    renamed = rename(session, "cable", "kabel")
    library.suggest_tag(session, TagSuggestion(SuggestionOrigin.RULE, clip, "kabel", {}, uuid4()))

    library.undo(session, OWNER, renamed)

    assert listed(session) == {"cable"}


def test_a_tag_that_comes_back_on_a_model_comes_back_in_the_list(session: Session) -> None:
    comb = add(session, "Comb", "cable")
    removed = library.remove_tag(session, OWNER, comb, "cable")
    library.delete_tag(session, OWNER, tag_id(session, "cable"))
    assert removed is not None
    assert listed(session) == set()

    library.undo(session, OWNER, removed)

    assert listed(session) == {"cable"}
    found = library.ranked_models(session, LibraryQuery(tag_ids=(tag_id(session, "cable"),)))
    assert found.model_ids == (comb,)


def test_a_removed_tag_that_was_renamed_does_not_come_back(session: Session) -> None:
    comb = add(session, "Comb", "cable")
    removed = library.remove_tag(session, OWNER, comb, "cable")
    assert removed is not None
    renamed = rename(session, "cable", "kabel")
    assert not is_possible(session, removed)

    refuse(session, removed)
    assert listed(session) == {"kabel"}

    # With the old name back, the removal is again as it was.
    library.undo(session, OWNER, renamed)
    library.undo(session, OWNER, removed)
    assert listed(session) == {"cable"}


def test_a_tag_that_a_new_model_has_cannot_be_taken_back(session: Session) -> None:
    made = library.create_tag(session, OWNER, "foo").event_id
    assert made is not None
    add(session, "Comb", "foo")
    assert not is_possible(session, made)

    refuse(session, made)

    assert listed(session) == {"foo"}
