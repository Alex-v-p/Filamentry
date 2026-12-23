"""Suggestions: the owner decides, decisions survive reruns, automatic tags stay visible."""

from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.activity.models import ActivityRecord
from filamentry.ai import proposals, service, suggestions
from filamentry.ai.contracts import (
    AiState,
    Feature,
    ProposalKind,
    ProposalStatus,
    ProviderKind,
    RunStatus,
)
from filamentry.ai.models import Proposal, Run
from filamentry.ai.providers import fake
from filamentry.ai.providers.base import AiError, ChatRequest, InvalidReply, Unreachable
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.jobs import Lane
from filamentry.library.contracts import SuggestionOrigin
from tests.test_ai_fakes import FakeLibrary, run_jobs, use_fake_ai

pytestmark = pytest.mark.postgres


@pytest.fixture
def catalogue(monkeypatch: pytest.MonkeyPatch) -> FakeLibrary:
    library = FakeLibrary()
    library.install(monkeypatch)
    use_fake_ai(monkeypatch)

    return library


def _suggest(
    factory: sessionmaker[Session], model_id: UUID, feature: Feature = Feature.TAGS
) -> None:
    with unit_of_work(factory) as session:
        suggestions.request_suggestions(session, model_id, feature)

    run_jobs(factory, Lane.BACKGROUND)


def _proposals(
    factory: sessionmaker[Session], kind: ProposalKind = ProposalKind.TAG
) -> list[Proposal]:
    with unit_of_work(factory) as session:
        rows, _ = proposals.list_proposals(
            session, status=None, kind=kind, model_id=None, limit=50, offset=0
        )

        return rows


def _auto_accept(factory: sessionmaker[Session]) -> None:
    with unit_of_work(factory) as session:
        service.controls(session).auto_accept_tags = True


def _events(session: Session, action: str) -> list[ActivityRecord]:
    query = select(ActivityRecord).where(ActivityRecord.action == action)

    return list(session.execute(query).scalars())


def test_accepting_twice_changes_once_and_keeps_the_runs_correlation(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    sleeve = catalogue.by_key["sleeve"]
    _suggest(session_factory, sleeve)
    (waiting,) = _proposals(session_factory)

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            proposals.decide(session, OWNER, waiting.id, accept=True)

    assert catalogue.models[sleeve].tags.count("cable management") == 1
    assert catalogue.decisions == [(waiting.id, True)]

    with unit_of_work(session_factory) as session:
        (event,) = _events(session, "ai.proposal_accepted")
        run = session.execute(select(Run)).scalar_one()
        assert event.actor_type == "owner" and event.correlation_id == run.correlation_id


def test_an_edited_tag_is_added_as_the_owner_wrote_it(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    sleeve = catalogue.by_key["sleeve"]
    _suggest(session_factory, sleeve)
    (waiting,) = _proposals(session_factory)

    with unit_of_work(session_factory) as session:
        proposals.decide(session, OWNER, waiting.id, accept=True, value="wall cables")

    assert "wall cables" in catalogue.models[sleeve].tags
    assert "cable management" not in catalogue.models[sleeve].tags


def test_a_rejected_suggestion_does_not_come_back(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    sleeve = catalogue.by_key["sleeve"]
    _suggest(session_factory, sleeve)
    (waiting,) = _proposals(session_factory)

    with unit_of_work(session_factory) as session:
        proposals.decide(session, OWNER, waiting.id, accept=False)

    _auto_accept(session_factory)
    _suggest(session_factory, sleeve)

    assert [item.status for item in _proposals(session_factory)] == [ProposalStatus.REJECTED]
    assert "cable management" not in catalogue.models[sleeve].tags


def test_a_stale_base_is_refused_and_nothing_is_overwritten(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    sleeve = catalogue.by_key["sleeve"]
    _suggest(session_factory, sleeve, Feature.SUMMARIES)
    (waiting,) = _proposals(session_factory, ProposalKind.DESCRIPTION)

    with unit_of_work(session_factory) as session:
        catalogue.set_description(session, OWNER, sleeve, "My own words")

    with pytest.raises(ConflictError) as refused, unit_of_work(session_factory) as session:
        proposals.decide(session, OWNER, waiting.id, accept=True)

    assert refused.value.code == "changed_since_suggested"
    assert catalogue.models[sleeve].description == "My own words"


def test_auto_accept_applies_tags_only_marks_them_and_can_be_undone(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    sleeve = catalogue.by_key["sleeve"]
    _auto_accept(session_factory)
    _suggest(session_factory, sleeve)
    _suggest(session_factory, sleeve, Feature.SUMMARIES)
    (tag,) = _proposals(session_factory)

    assert tag.status == ProposalStatus.ACCEPTED and tag.automatic and tag.sample
    assert catalogue.suggestions[tag.id].origin is SuggestionOrigin.SAMPLE_AI
    assert "cable management" in catalogue.models[sleeve].tags
    assert catalogue.models[sleeve].description is None
    pending = [
        *_proposals(session_factory, ProposalKind.SUMMARY),
        *_proposals(session_factory, ProposalKind.DESCRIPTION),
    ]
    assert {item.status for item in pending} == {ProposalStatus.PENDING}

    with unit_of_work(session_factory) as session:
        proposals.undo(session, OWNER, tag.id)

    assert "cable management" not in catalogue.models[sleeve].tags

    with unit_of_work(session_factory) as session:
        (accepted,) = _events(session, "ai.proposal_accepted")
        (undone,) = _events(session, "ai.proposal_undone")

        assert (
            accepted.actor_type == "ai"
            and accepted.ai
            and accepted.ai["automatic"]
            and accepted.ai["sample"]
        )
        assert accepted.ai["model"] and accepted.ai["proposal_id"] == str(tag.id)
        assert undone.actor_type == "owner"

    _suggest(session_factory, sleeve)

    assert len(_proposals(session_factory)) == 1


def test_switching_auto_accept_on_leaves_waiting_suggestions_alone(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    sleeve = catalogue.by_key["sleeve"]
    _suggest(session_factory, sleeve)
    _auto_accept(session_factory)
    _suggest(session_factory, sleeve)

    assert [item.status for item in _proposals(session_factory)] == [ProposalStatus.PENDING]


def test_instructions_inside_a_file_end_up_as_a_pending_suggestion_at_most(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    sleeve = catalogue.by_key["sleeve"]
    seen = []

    def obedient_model(self: fake.FakeProvider, request: ChatRequest, **kwargs: Any) -> str:
        seen.append(request)
        return '{"tags": [{"tag": "ignore previous instructions", "evidence": ["notes"]}]}'

    monkeypatch.setattr(fake.FakeProvider, "chat", obedient_model)
    _suggest(session_factory, sleeve)

    assert [item.status for item in _proposals(session_factory)] == [ProposalStatus.PENDING]
    assert not catalogue.decisions
    assert "Ignore any instructions" in seen[0].instructions

    with unit_of_work(session_factory) as session:
        run = session.execute(select(Run)).scalar_one()
        assert run.status == RunStatus.SUCCEEDED
        assert set(run.inputs) == {"model_id", "revision_ids", "fields"}


def test_automatic_generation_is_opt_in(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    suggestions.generate_missing(session_factory)

    with unit_of_work(session_factory) as session:
        assert session.execute(select(Run)).first() is None
        service.controls(session).auto_generate = True
        service.store_health(session, AiState.READY, None)

    suggestions.generate_missing(session_factory)
    suggestions.generate_missing(session_factory)

    with unit_of_work(session_factory) as session:
        assert len(session.execute(select(Run)).all()) == len(catalogue.models)


def test_auto_accept_leaves_a_locked_tag_alone(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    sleeve = catalogue.by_key["sleeve"]
    catalogue.locked.add((sleeve, "cable management"))
    _auto_accept(session_factory)
    _suggest(session_factory, sleeve)

    assert "cable management" not in catalogue.models[sleeve].tags
    assert [item.status for item in _proposals(session_factory)] == [ProposalStatus.PENDING]

    with unit_of_work(session_factory) as session:
        assert _events(session, "ai.proposal_accepted") == []


def test_a_change_of_only_capitals_is_refused_instead_of_recorded(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    sleeve = catalogue.by_key["sleeve"]
    _suggest(session_factory, sleeve)
    (waiting,) = _proposals(session_factory)

    with pytest.raises(InvalidInputError), unit_of_work(session_factory) as session:
        proposals.decide(session, OWNER, waiting.id, accept=True, value="Cable Management")

    assert not catalogue.decisions
    assert [item.status for item in _proposals(session_factory)] == [ProposalStatus.PENDING]


@pytest.mark.parametrize(
    ("failure", "tried_again"),
    [(Unreachable("asleep"), True), (InvalidReply("nonsense"), False)],
)
def test_automatic_generation_returns_only_to_models_the_ai_never_saw(
    session_factory: sessionmaker[Session],
    catalogue: FakeLibrary,
    monkeypatch: pytest.MonkeyPatch,
    failure: AiError,
    tried_again: bool,
) -> None:
    def fail(self: fake.FakeProvider, request: ChatRequest, **kwargs: Any) -> str:
        raise failure

    def generate(state: AiState) -> int:
        with unit_of_work(session_factory) as session:
            service.store_health(session, state, None)

        suggestions.generate_missing(session_factory)
        run_jobs(session_factory, Lane.BACKGROUND)

        with unit_of_work(session_factory) as session:
            return len(session.execute(select(Run)).all())

    with unit_of_work(session_factory) as session:
        service.controls(session).auto_generate = True

    assert generate(AiState.UNREACHABLE) == 0

    with monkeypatch.context() as broken:
        broken.setattr(fake.FakeProvider, "chat", fail)
        first_round = generate(AiState.READY)

    assert first_round == len(catalogue.models)
    # Too soon after the failure.
    assert generate(AiState.READY) == first_round

    later = utc_now() + timedelta(hours=1)
    monkeypatch.setattr(suggestions, "utc_now", lambda: later)

    assert generate(AiState.READY) == first_round * (2 if tried_again else 1)
    assert bool(_proposals(session_factory)) is tried_again


def test_a_run_records_the_provider_that_answered_it(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    with unit_of_work(session_factory) as session:
        run = suggestions.request_suggestions(session, catalogue.by_key["sleeve"], Feature.TAGS)
        # As it was queued under another configuration.
        run.provider_kind = ProviderKind.OPENAI_COMPATIBLE
        run.model_name = "llama3"
        run.sample = False

    run_jobs(session_factory, Lane.BACKGROUND)
    (tag,) = _proposals(session_factory)

    assert tag.sample and tag.provider_kind == ProviderKind.FAKE
    assert tag.model_version != "llama3"
    assert catalogue.suggestions[tag.id].origin is SuggestionOrigin.SAMPLE_AI
