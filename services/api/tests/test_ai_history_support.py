"""What the tests about the AI module's history share. Holds no tests itself."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEntry, ActivityFilter
from filamentry.ai import proposals, suggestions
from filamentry.ai.contracts import Feature, ProposalKind
from filamentry.core.correlation import correlation
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from filamentry.library.views import model_detail
from tests.test_ai_fakes import run_jobs, use_fake_ai

TAG = "cable management"  # what the sample AI suggests for a model named after a cable


@pytest.fixture
def clip(session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> UUID:
    """A model in the real library that the sample AI has a tag and a description for."""
    use_fake_ai(monkeypatch)

    with unit_of_work(session_factory) as session:
        return library.create_model(session, OWNER, NewModel("Cable clip", tags=("desk",))).model_id


def suggest(
    factory: sessionmaker[Session], model_id: UUID, feature: Feature = Feature.TAGS
) -> None:
    with correlation(str(uuid4())), unit_of_work(factory) as session:
        suggestions.request_suggestions(session, model_id, feature)

    run_jobs(factory, Lane.ASK if feature is Feature.SUMMARIES else Lane.BACKGROUND)


def proposal_of(
    factory: sessionmaker[Session], model_id: UUID, kind: ProposalKind = ProposalKind.TAG
) -> UUID:
    with unit_of_work(factory) as session:
        (found,), _ = proposals.list_proposals(
            session, status=None, kind=kind, model_id=model_id, limit=10, offset=0
        )

        return found.id


def entries_of(session: Session, item_id: UUID) -> list[ActivityEntry]:
    """What is found when the owner asks for the history of one thing, newest first."""
    entries, _ = activity.list_events(session, ActivityFilter(item_ids=(item_id,)), limit=100)

    return entries


def actions_of(session: Session, item_id: UUID) -> list[str]:
    """Oldest first."""
    return [entry.action for entry in reversed(entries_of(session, item_id))]


def rename(session: Session, model_id: UUID, name: str) -> None:
    now = model_detail(session, model_id)
    library.update_model(
        session,
        OWNER,
        model_id,
        version=now.version,
        details=library.ModelDetails(
            name=name,
            description=now.description,
            creator=now.creator,
            origin=now.origin,
            licence=now.licence,
            attribution=now.attribution,
            notes=now.notes,
        ),
        aliases=now.aliases,
        collections=now.collections,
    )
    session.flush()
