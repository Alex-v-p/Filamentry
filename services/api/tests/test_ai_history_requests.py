"""One request for several models is one group in the history, whatever runs it starts."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.ai import suggestions
from filamentry.ai.contracts import Feature
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_ai_fakes import run_jobs
from tests.test_ai_history_support import actions_of, clip, entries_of

pytestmark = pytest.mark.postgres
__all__ = ["clip"]


def _more_models(factory: sessionmaker[Session], *names: str) -> list[UUID]:
    with unit_of_work(factory) as session:
        return [library.create_model(session, OWNER, NewModel(name)).model_id for name in names]


def _ask_for_tags(client: TestClient, model_ids: list[UUID], key: str) -> list[UUID]:
    answer = client.post(
        "/api/v1/ai/suggestions",
        json={"model_ids": [str(model_id) for model_id in model_ids]},
        headers={"Idempotency-Key": key},
    )
    assert answer.status_code == 200

    return [UUID(run["id"]) for run in answer.json()["runs"]]


def test_asking_for_several_models_is_one_group_with_one_title(
    client: TestClient, session_factory: sessionmaker[Session], clip: UUID
) -> None:
    models = [clip, *_more_models(session_factory, "Cable comb", "Cable tray")]

    # The same click delivered twice, then a second click while all of them still wait.
    run_ids = _ask_for_tags(client, models, "first-click")
    assert _ask_for_tags(client, models, "first-click") == run_ids
    assert _ask_for_tags(client, models, "second-click") == run_ids

    run_jobs(session_factory, Lane.BACKGROUND)

    with session_factory() as session:
        asked = the_entry(session, "ai.run_requested")
        check_entry(
            asked,
            reads="Asked for tag suggestions for 3 models",
            linked={*models, *run_ids},
            own=dict.fromkeys(models, ("You asked for tag suggestions", "")),
        )

        suggested, _ = activity.list_events(
            session, ActivityFilter(actions=("ai.proposal_proposed",)), limit=10
        )
        assert len(suggested) == len(models)
        assert {entry.correlation_id for entry in suggested} == {asked.correlation_id}


def test_a_model_that_was_waiting_already_is_left_out_of_a_new_request(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    (comb,) = _more_models(session_factory, "Cable comb")

    with unit_of_work(session_factory) as session:
        suggestions.request_suggestions(session, clip, Feature.TAGS)
        suggestions.request_for_models(session, [clip, comb, comb], [Feature.TAGS])

        assert actions_of(session, clip).count("ai.run_requested") == 1
        newest = entries_of(session, comb)[0]
        check_entry(
            newest,
            reads="Asked for tag suggestions for [Cable comb]",
            linked={comb},
            own={comb: ("You asked for tag suggestions", "")},
        )


def test_tags_and_descriptions_of_one_request_are_two_titles_in_one_group(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    features = [Feature.TAGS, Feature.SUMMARIES]
    models = [clip, *_more_models(session_factory, "Cable comb")]

    with unit_of_work(session_factory) as session:
        suggestions.request_for_models(session, models, features)

        descriptions, tags, _ = entries_of(session, clip)
        assert written_out(tags.sentence) == "Asked for tag suggestions for 2 models"
        assert written_out(descriptions.sentence) == "Asked for a description for 2 models"
        assert descriptions.correlation_id == tags.correlation_id
