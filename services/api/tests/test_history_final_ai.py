"""What the history says when AI suggestions are decided: a tag that is there, several models."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER, ActivityEntry
from filamentry.ai import proposals, suggestions
from filamentry.ai.contracts import Feature, ProposalKind, ProposalStatus
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError
from filamentry.core.jobs import Lane
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from filamentry.library.models import Tag
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_ai_fakes import run_jobs
from tests.test_ai_history_support import TAG, actions_of, clip, entries_of, proposal_of, suggest

pytestmark = pytest.mark.postgres
__all__ = ["clip"]

type Factory = sessionmaker[Session]


# --- A tag that the model has already -----------------------------------------------------------


@pytest.mark.parametrize("is_listed_first", [False, True])
@pytest.mark.parametrize("own_tag", [TAG, "cablemanagement"])
def test_accepting_a_tag_that_is_there_adds_nothing_and_counts_as_accepted(
    session_factory: Factory, clip: UUID, own_tag: str, is_listed_first: bool
) -> None:
    suggest(session_factory, clip)
    proposal_id = proposal_of(session_factory, clip)

    with unit_of_work(session_factory) as session:
        library.add_tag(session, OWNER, clip, own_tag)
        tags_before = library.model_context(session, clip).tags

    # Looking at the suggestions can already have closed this one.
    if is_listed_first:
        proposal_of(session_factory, clip)

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            decided = proposals.decide(session, OWNER, proposal_id, accept=True)
            assert decided.status == ProposalStatus.ACCEPTED
            assert proposals.message_about(decided) == f"It already has “{own_tag}”."

    with session_factory() as session:
        accepted = the_entry(session, "ai.proposal_accepted")
        under = f'It already had the tag "{own_tag}".'
        check_entry(
            accepted,
            reads=f"Accepted #{TAG}#",
            under=under,
            linked={clip},
            own={clip: (f"You accepted #{TAG}#", under)},
        )
        assert accepted.undo.reason == "not_offered"
        assert accepted.correlation_id == the_entry(session, "ai.run_requested").correlation_id
        # It is the last step: nothing was added, and nothing was refused.
        assert actions_of(session, clip)[-1] == "ai.proposal_accepted"
        assert library.model_context(session, clip).tags == tags_before
        assert session.query(Tag).filter_by(model_id=clip, state="rejected").count() == 0


def test_the_answer_has_the_message_and_there_is_nothing_to_undo(
    client: TestClient, session_factory: Factory, clip: UUID
) -> None:
    suggest(session_factory, clip)
    proposal_id = proposal_of(session_factory, clip)

    with unit_of_work(session_factory) as session:
        library.add_tag(session, OWNER, clip, "cablemanagement")

    decisions = [{"proposal_id": str(proposal_id), "accept": True}]
    many = client.post(
        "/api/v1/ai/proposals/decisions",
        json={"decisions": decisions},
        headers={"Idempotency-Key": str(uuid4())},
    ).json()
    url = f"/api/v1/ai/proposals/{proposal_id}"
    one = client.post(f"{url}/accept", json={}, headers={"Idempotency-Key": str(uuid4())}).json()
    undo = client.post(f"{url}/undo", headers={"Idempotency-Key": str(uuid4())})

    message = "It already has “cablemanagement”."
    assert (many["results"][0]["status"], many["results"][0]["message"]) == ("accepted", message)
    assert (one["status"], one["existing_tag"], one["message"]) == (
        "accepted",
        "cablemanagement",
        message,
    )
    assert (undo.status_code, undo.json()["code"]) == (409, "not_undoable")


def test_a_tag_that_was_there_is_not_suggested_again_in_another_spelling(
    session_factory: Factory, clip: UUID
) -> None:
    suggest(session_factory, clip)
    proposal_id = proposal_of(session_factory, clip)

    with unit_of_work(session_factory) as session:
        library.add_tag(session, OWNER, clip, "cablemanagement")
        proposals.decide(session, OWNER, proposal_id, accept=True)
        library.remove_tag(session, OWNER, clip, "cablemanagement")

    suggest(session_factory, clip)

    # Still only the first one, and taking it back stays refused.
    assert proposal_of(session_factory, clip) == proposal_id

    with unit_of_work(session_factory) as session, pytest.raises(ConflictError):
        proposals.undo(session, OWNER, proposal_id)


def test_a_tag_accepted_in_the_library_in_another_spelling_closes_the_suggestion(
    client: TestClient, session_factory: Factory, clip: UUID
) -> None:
    suggest(session_factory, clip)
    proposal_id = proposal_of(session_factory, clip)

    with unit_of_work(session_factory) as session:
        library.add_tag(session, OWNER, clip, "cablemanagement")

    # The second request comes from an old tab.
    for _ in range(2):
        decided = client.post(
            f"/api/v1/library/tag-proposals/{proposal_id}/decision",
            json={"accept": True},
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert decided.status_code == 200, decided.text

    assert proposal_of(session_factory, clip) == proposal_id

    with session_factory() as session:
        closed = proposals.get(session, proposal_id)
        assert closed.status == ProposalStatus.ACCEPTED
        assert proposals.message_about(closed) == "It already has “cablemanagement”."
        assert library.model_context(session, clip).tags == ("cablemanagement", "desk")
        assert actions_of(session, clip)[-1] == "tag.accepted"
        assert "ai.proposal_accepted" not in actions_of(session, clip)


@pytest.mark.parametrize("word", ["desk", "DESK"])
def test_changing_a_suggestion_to_a_tag_that_is_there_only_turns_the_suggested_one_down(
    session_factory: Factory, clip: UUID, word: str
) -> None:
    suggest(session_factory, clip)
    proposal_id = proposal_of(session_factory, clip)

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            decided = proposals.decide(session, OWNER, proposal_id, accept=True, value=word)
            assert decided.status == ProposalStatus.ACCEPTED
            assert proposals.message_about(decided) == "It already has “desk”."

    with session_factory() as session:
        under = (
            'It already had the tag "desk". '
            "Cable management won't be suggested again for this model."
        )
        words = f"ccepted #{word}#, rejected ?{TAG}?"
        check_entry(
            the_entry(session, "ai.proposal_accepted"),
            reads=f"A{words}",
            under=under,
            linked={clip},
            own={clip: (f"You a{words}", under)},
        )
        assert actions_of(session, clip)[-1] == "ai.proposal_accepted"
        assert library.model_context(session, clip).tags == ("desk",)
        [refused] = session.query(Tag).filter_by(model_id=clip, state="rejected")
        assert refused.label == TAG


# --- Steps of a group for several models --------------------------------------------------------


def _own_sentence(entry: ActivityEntry, model_id: UUID) -> str:
    return next(written_out(item.sentence) for item in entry.items if item.id == model_id)


def test_the_steps_for_several_models_name_the_model(session_factory: Factory, clip: UUID) -> None:
    with unit_of_work(session_factory) as session:
        comb = library.create_model(session, OWNER, NewModel("Cable comb")).model_id
        features = [Feature.TAGS, Feature.SUMMARIES]
        suggestions.request_for_models(session, [clip, comb], features)

    # The owner waits for a description, so that stands with the questions (D8, "AI settings").
    for lane in (Lane.BACKGROUND, Lane.ASK):
        run_jobs(session_factory, lane)

    decisions = [
        (clip, ProposalKind.TAG, True, None),
        (comb, ProposalKind.TAG, True, "wall"),
        (clip, ProposalKind.DESCRIPTION, True, None),
        (comb, ProposalKind.DESCRIPTION, False, None),
    ]

    for model_id, kind, accept, value in decisions:
        proposal_id = proposal_of(session_factory, model_id, kind)

        with unit_of_work(session_factory) as session:
            proposals.decide(session, OWNER, proposal_id, accept=accept, value=value)

    with session_factory() as session:
        of_clip = entries_of(session, clip)
        of_comb = entries_of(session, comb)

    assert {written_out(entry.sentence) for entry in of_clip} >= {
        "Asked for tag suggestions for 2 models",
        "Asked for descriptions of 2 models",
        f"Suggested the tag ?{TAG}? for [Cable clip]",
        "Suggested a description of [Cable clip]",
        f"Accepted #{TAG}# for [Cable clip]",
        f"Added the tag #{TAG}# to [Cable clip]",
        "Accepted the description of [Cable clip]",
        "Added the description of [Cable clip]",
    }
    assert {written_out(entry.sentence) for entry in of_comb} >= {
        f"Accepted #wall# for [Cable comb], rejected ?{TAG}?",
        "Added the tag #wall# to [Cable comb]",
        "Rejected the description of [Cable comb]",
    }

    # The history of the model itself never names it.
    assert {_own_sentence(entry, clip) for entry in of_clip} >= {
        f"AI suggested the tag ?{TAG}?",
        f"You accepted #{TAG}#",
        f"Filamentry added the tag #{TAG}#",
        "You accepted the description",
    }
    assert f"You accepted #wall#, rejected ?{TAG}?" in {
        _own_sentence(entry, comb) for entry in of_comb
    }


def test_a_rejected_tag_of_a_group_for_several_models_names_the_model(
    session_factory: Factory, clip: UUID
) -> None:
    with unit_of_work(session_factory) as session:
        comb = library.create_model(session, OWNER, NewModel("Cable comb")).model_id
        suggestions.request_for_models(session, [clip, comb], [Feature.TAGS])

    run_jobs(session_factory, Lane.BACKGROUND)
    proposal_id = proposal_of(session_factory, comb)

    with unit_of_work(session_factory) as session:
        proposals.decide(session, OWNER, proposal_id, accept=False)
        rejected = the_entry(session, "ai.proposal_rejected")
        assert written_out(rejected.sentence) == f"Rejected ?{TAG}? for [Cable comb]"


# --- Settings -----------------------------------------------------------------------------------


def test_the_time_between_pictures_is_no_setting(client: TestClient) -> None:
    controls = client.get("/api/v1/ai/controls").json()

    assert "detection_persistence_s" in controls
    assert "detection_interval_s" not in controls
