"""One history entry per decision on a tag from AI, found from its model, with a working undo."""

from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import (
    OWNER,
    ActivityOutcome,
    ActivityResult,
    ActorType,
    UndoAvailability,
)
from filamentry.ai import history_text, proposals, service
from filamentry.ai.contracts import ProposalStatus
from filamentry.ai.history_text import Words
from filamentry.core.database import unit_of_work
from filamentry.library import service as library
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_ai_history_support import (
    TAG,
    actions_of,
    clip,
    entries_of,
    proposal_of,
    rename,
    suggest,
)

pytestmark = pytest.mark.postgres
__all__ = ["clip"]

BASIS = "Based on its name."


def _accept(factory: sessionmaker[Session], model_id: UUID, value: str | None = None) -> UUID:
    suggest(factory, model_id)
    proposal_id = proposal_of(factory, model_id)

    with unit_of_work(factory) as session:
        proposals.decide(session, OWNER, proposal_id, accept=True, value=value)

    return proposal_id


def _add_by_ai(factory: sessionmaker[Session], model_id: UUID) -> UUID:
    with unit_of_work(factory) as session:
        service.controls(session).auto_accept_tags = True

    suggest(factory, model_id)

    return proposal_of(factory, model_id)


def test_asking_suggesting_and_accepting_are_one_group_of_three_entries(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    proposal_id = _accept(session_factory, clip)

    with unit_of_work(session_factory) as session:
        proposals.decide(session, OWNER, proposal_id, accept=True)

    with session_factory() as session:
        accepted, suggested, asked, _ = entries_of(session, clip)
        run_id = UUID(accepted.ai["run_id"]) if accepted.ai else None

        assert run_id is not None
        assert asked.actor_type is ActorType.OWNER
        check_entry(
            asked,
            reads="Asked for tag suggestions for [Cable clip]",
            linked={clip, run_id},
            own={clip: ("You asked for tag suggestions", "")},
        )

        assert (suggested.actor_type, suggested.outcome) == (ActorType.AI, ActivityOutcome.PROPOSED)
        check_entry(
            suggested,
            reads=f"Suggested the tag ?{TAG}?",
            under=BASIS,
            linked={clip, run_id},
            own={clip: (f"AI suggested the tag ?{TAG}?", BASIS)},
        )

        assert accepted.actor_type is ActorType.OWNER
        check_entry(
            accepted,
            reads=f"Accepted #{TAG}#",
            linked={clip, run_id},
            own={clip: (f"You accepted #{TAG}#", "")},
        )
        assert accepted.changes == {"tags": {"from": ["desk"], "to": [TAG, "desk"]}}
        assert accepted.ai and accepted.ai["sample"] and accepted.ai["model"] == "sample-text-1"

        # What AI made about a model is a real record, on the real clock.
        assert not any(entry.sample for entry in (asked, suggested, accepted))
        assert len({entry.correlation_id for entry in (asked, suggested, accepted)}) == 1


def test_a_rejection_is_one_entry_without_undo(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    suggest(session_factory, clip)
    proposal_id = proposal_of(session_factory, clip)

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            proposals.decide(session, OWNER, proposal_id, accept=False)

    with session_factory() as session:
        entry = the_entry(session, "ai.proposal_rejected")
        under = "Cable management won't be suggested again for this model."
        check_entry(
            entry,
            reads=f"Rejected ?{TAG}?",
            under=under,
            linked={clip},
            own={clip: (f"You rejected ?{TAG}?", under)},
        )
        assert entry.outcome is ActivityOutcome.REJECTED
        assert entry.undo.reason == "not_offered"
        assert actions_of(session, clip)[1:] == [
            "ai.run_requested",
            "ai.proposal_proposed",
            "ai.proposal_rejected",
        ]


def test_another_tag_of_the_owner_is_accepted_and_the_suggested_one_rejected(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    _accept(session_factory, clip, value="wall  cables")

    with unit_of_work(session_factory) as session:
        entry = the_entry(session, "ai.proposal_accepted")
        assert written_out(entry.sentence) == f"Accepted #wall cables#, rejected ?{TAG}?"
        assert entry.changes["tags"]["to"] == ["desk", "wall cables"]

        library.remove_tag(session, OWNER, clip, "wall cables")

    with session_factory() as session:
        entry = the_entry(session, "ai.proposal_accepted")
        assert entry.undo.availability is UndoAvailability.IMPOSSIBLE


def test_a_tag_that_ai_adds_by_itself_is_one_entry_that_can_be_undone(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    proposal_id = _add_by_ai(session_factory, clip)
    under = f"Added by AI without asking, as you allowed. {BASIS}"

    with session_factory() as session:
        assert actions_of(session, clip)[1:] == ["ai.run_requested", "ai.proposal_accepted"]
        added = the_entry(session, "ai.proposal_accepted")
        assert added.actor_type is ActorType.AI
        assert added.undo.availability is UndoAvailability.POSSIBLE
        check_entry(
            added,
            reads=f'Added the tag "{TAG}" to [Cable clip]',
            under=under,
            linked={clip},
            own={clip: (f'AI added the tag "{TAG}"', under)},
        )

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            proposals.undo(session, OWNER, proposal_id)

    with session_factory() as session:
        undone = the_entry(session, "ai.proposal_undone")
        added = the_entry(session, "ai.proposal_accepted")
        assert undone.undoes_event_id == added.id
        assert added.result is ActivityResult.UNDONE
        assert written_out(undone.sentence) == f'Undid the tag "{TAG}" on [Cable clip]'
        assert written_out(undone.detail).startswith(f"Tags: {TAG}, desk to desk. Undoes the entry")
        assert undone.actor_type is ActorType.OWNER


def test_undoing_an_accepted_tag_names_the_entry_it_undoes(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    proposal_id = _accept(session_factory, clip)

    with unit_of_work(session_factory) as session:
        proposals.undo(session, OWNER, proposal_id)

    with session_factory() as session:
        accepted = the_entry(session, "ai.proposal_accepted")
        assert the_entry(session, "ai.proposal_undone").undoes_event_id == accepted.id


def test_changing_the_tag_in_the_library_ends_the_undo(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    proposal_id = _add_by_ai(session_factory, clip)

    with unit_of_work(session_factory) as session:
        library.set_tag_lock(session, OWNER, clip, TAG, True)

    with session_factory() as session:
        added = the_entry(session, "ai.proposal_accepted")
        assert added.undo.by_event_id == the_entry(session, "tag.locked").id

    with unit_of_work(session_factory) as session:
        library.remove_tag(session, OWNER, clip, TAG)
        proposals.undo(session, OWNER, proposal_id)
        after_removing = actions_of(session, clip)[-1]

    # The tag was gone already, so taking it back changed nothing on the model.
    assert after_removing == "tag.removed"


def test_deciding_a_tag_ends_the_undo_of_what_the_library_did_with_it(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    proposal_id = _add_by_ai(session_factory, clip)

    with unit_of_work(session_factory) as session:
        library.set_tag_lock(session, OWNER, clip, TAG, True)
        library.set_tag_lock(session, OWNER, clip, TAG, False)
        proposals.undo(session, OWNER, proposal_id)

        # Its own entry was no longer the last change, so this reads as removing the tag.
        taken_back = the_entry(session, "ai.proposal_undone")
        assert written_out(taken_back.sentence) == f'Removed the tag "{TAG}" from [Cable clip]'
        assert taken_back.undoes_event_id is None
        assert the_entry(session, "tag.unlocked").undo.by_event_id == taken_back.id


def test_a_tag_accepted_in_the_library_is_taken_back_as_a_removed_tag(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    suggest(session_factory, clip)
    proposal_id = proposal_of(session_factory, clip)

    with unit_of_work(session_factory) as session:
        library.decide_tag(session, OWNER, proposal_id, accept=True, logged_by_ai_module=False)

    with unit_of_work(session_factory) as session:
        proposals.list_proposals(session, status=None, kind=None, model_id=clip, limit=10, offset=0)
        assert proposals.undo(session, OWNER, proposal_id).status == ProposalStatus.UNDONE
        assert actions_of(session, clip)[-2:] == ["tag.accepted", "ai.proposal_undone"]


def test_a_tag_the_owner_typed_himself_gives_no_second_entry(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    suggest(session_factory, clip)
    proposal_id = proposal_of(session_factory, clip)

    with unit_of_work(session_factory) as session:
        library.add_tag(session, OWNER, clip, TAG)
        proposals.decide(session, OWNER, proposal_id, accept=True)
        assert actions_of(session, clip)[-1] == "tag.added"


def test_a_tag_that_is_there_in_another_spelling_is_written_down_as_rejected(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    suggest(session_factory, clip)
    proposal_id = proposal_of(session_factory, clip)

    # For the library this is another tag; for the suggestions it is the same one.
    with unit_of_work(session_factory) as session:
        library.add_tag(session, OWNER, clip, "cablemanagement")

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            decided = proposals.decide(session, OWNER, proposal_id, accept=True)
            assert decided.status == ProposalStatus.SUPERSEDED

    with session_factory() as session:
        entry = the_entry(session, "ai.proposal_rejected")
        assert written_out(entry.sentence) == f"Rejected ?{TAG}?"
        assert entry.correlation_id == the_entry(session, "ai.run_requested").correlation_id
        assert library.model_context(session, clip).tags == ("cablemanagement", "desk")


def test_stored_entries_keep_their_words(
    session_factory: sessionmaker[Session], clip: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add_by_ai(session_factory, clip)

    with session_factory() as session:
        before = [
            (entry.sentence, entry.detail, entry.items) for entry in entries_of(session, clip)
        ]

    monkeypatch.setattr(
        history_text, "tag_added_by_ai", lambda *args: Words(sentence=t"Other words {args[1]}")
    )
    monkeypatch.setattr(history_text, "run_requested", lambda *args: Words(sentence=t"Other {1}"))

    with unit_of_work(session_factory) as session:
        rename(session, clip, "Desk clip")

    with session_factory() as session:
        _, *after = entries_of(session, clip)
        assert [(entry.sentence, entry.detail, entry.items) for entry in after] == before
        assert "[Cable clip]" in written_out(the_entry(session, "ai.proposal_accepted").sentence)
