"""Rejecting a tag suggestion never conflicts and never takes away what the owner chose."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, SuggestionOrigin, TagSuggestion
from filamentry.library.views import model_detail

pytestmark = pytest.mark.postgres


@pytest.fixture
def model_id(session: Session) -> UUID:
    return library.create_model(session, OWNER, NewModel("Clip")).model_id


def _suggest(session: Session, model_id: UUID) -> UUID:
    proposal_id = uuid4()
    library.suggest_tag(
        session, TagSuggestion(SuggestionOrigin.AI, model_id, "bracket", {}, proposal_id)
    )

    return proposal_id


def _tags(session: Session, model_id: UUID) -> dict[str, str]:
    return {tag.tag: tag.state for tag in model_detail(session, model_id).tags}


@pytest.mark.parametrize("locked", [False, True])
def test_rejecting_keeps_a_tag_that_was_typed_later(
    session: Session, model_id: UUID, locked: bool
) -> None:
    proposal_id = _suggest(session, model_id)
    library.add_tag(session, OWNER, model_id, "bracket")
    library.set_tag_lock(session, OWNER, model_id, "bracket", locked)

    library.decide_tag(session, OWNER, proposal_id, accept=False)
    library.decide_tag(session, OWNER, proposal_id, accept=False)

    assert _tags(session, model_id) == {"bracket": "locked" if locked else "manual"}


def test_rejecting_one_suggestion_keeps_the_tag_accepted_from_another(
    session: Session, model_id: UUID
) -> None:
    first = _suggest(session, model_id)
    second = _suggest(session, model_id)
    library.decide_tag(session, OWNER, second, accept=True)

    library.decide_tag(session, OWNER, first, accept=False)

    assert _tags(session, model_id) == {"bracket": "accepted"}


def test_an_accepted_suggestion_can_be_taken_back_after_unlocking(
    session: Session, model_id: UUID
) -> None:
    proposal_id = _suggest(session, model_id)
    library.decide_tag(session, OWNER, proposal_id, accept=True)
    library.set_tag_lock(session, OWNER, model_id, "bracket", True)
    library.set_tag_lock(session, OWNER, model_id, "bracket", False)

    library.decide_tag(session, OWNER, proposal_id, accept=False)

    assert _tags(session, model_id) == {}
