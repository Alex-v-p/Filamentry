"""Odd text and odd answers: refused with a reason, never stored and never a crash."""

from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai import proposals, suggestions, trials
from filamentry.ai.contracts import (
    Feature,
    ProposalKind,
    ProposalStatus,
    Sensitivity,
)
from filamentry.ai.models import Proposal, Trial, TrialFrame
from filamentry.ai.providers import fake
from filamentry.ai.providers.base import ChatRequest, InvalidReply
from filamentry.ai.providers.openai_compatible import OpenAiCompatibleProvider
from filamentry.ai.replies import TagsReply
from filamentry.core.database import unit_of_work
from filamentry.core.errors import InvalidInputError
from filamentry.core.jobs import Lane
from filamentry.core.settings import get_settings
from tests.test_ai_fakes import FakeLibrary, run_jobs, use_fake_ai

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize("text", ["a\x00b", "half an emoji \ud800"])
def test_unstorable_text_is_refused_with_a_reason(client: TestClient, text: str) -> None:
    escaped = text.replace("\x00", "\\u0000").replace("\ud800", "\\ud800")
    headers = {"Idempotency-Key": str(uuid4()), "Content-Type": "application/json"}

    question = client.post(
        "/api/v1/ai/ask", content=f'{{"question": "{escaped}"}}', headers=headers
    )
    trial = client.post("/api/v1/ai/trials", content=f'{{"name": "{escaped}"}}', headers=headers)
    filters = client.post(
        "/api/v1/ai/ask/filters",
        content=f'{{"library_filter": {{"tags": ["{escaped}"]}}}}',
        headers=headers,
    )

    assert [question.status_code, trial.status_code, filters.status_code] == [422, 422, 422]


def test_a_suggested_tag_with_invisible_characters_is_no_valid_reply() -> None:
    with pytest.raises(ValidationError):
        TagsReply.model_validate({"tags": [{"tag": "brac\x00ket"}]})


def test_a_very_deeply_nested_answer_is_an_invalid_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AI_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("FILAMENTRY_AI_TEXT_MODEL", "synthetic")
    get_settings.cache_clear()
    nested = b"[" * 400_000
    transport = httpx.MockTransport(lambda _: httpx.Response(200, content=nested))
    provider = OpenAiCompatibleProvider(get_settings(), transport)

    with pytest.raises(InvalidReply):
        provider.chat(ChatRequest("tags", "", {}, {}), timeout_s=5, checkpoint=lambda: None)


def _suggest_for_the_sleeve(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Proposal:
    library = FakeLibrary()
    library.install(monkeypatch)
    use_fake_ai(monkeypatch)

    with unit_of_work(factory) as session:
        suggestions.request_suggestions(session, library.by_key["sleeve"], Feature.TAGS)

    run_jobs(factory, Lane.BACKGROUND)

    with unit_of_work(factory) as session:
        rows, _ = proposals.list_proposals(
            session,
            status=ProposalStatus.PENDING,
            kind=ProposalKind.TAG,
            model_id=None,
            limit=50,
            offset=0,
        )

    return rows[0]


def test_evidence_names_only_what_the_model_was_given(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    reply = '{"tags": [{"tag": "clip", "evidence": ["name", "made up field"]}]}'
    monkeypatch.setattr(fake.FakeProvider, "chat", lambda *_, **__: reply)

    waiting = _suggest_for_the_sleeve(session_factory, monkeypatch)

    assert waiting.evidence["fields"] == ["name"]


def test_an_edited_tag_has_the_librarys_limit(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    waiting = _suggest_for_the_sleeve(session_factory, monkeypatch)

    with unit_of_work(session_factory) as session, pytest.raises(InvalidInputError):
        proposals.decide(session, OWNER, waiting.id, accept=True, value="x" * 301)


def test_a_long_trial_lets_other_background_work_go_first(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trials, "ROUND_S", 0)
    order: list[str] = []
    answer = fake.FakeProvider.chat

    def noted(self: fake.FakeProvider, request: ChatRequest, **kwargs: Any) -> str:
        order.append(request.task)

        return answer(self, request, **kwargs)

    monkeypatch.setattr(fake.FakeProvider, "chat", noted)
    library = FakeLibrary()
    library.install(monkeypatch)
    use_fake_ai(monkeypatch)
    frame_count = trials.MAX_ATTEMPTS + 2

    with unit_of_work(session_factory) as session:
        trial = trials.create(session, OWNER, "Synthetic", 30, Sensitivity.NORMAL, 30)

        for index in range(frame_count):
            trials.add_frame(session, trial.id, index * 30, None, b"<svg></svg>")

        trials.start(session, OWNER, trial.id)
        suggestions.request_suggestions(session, library.by_key["sleeve"], Feature.TAGS)

    run_jobs(session_factory, Lane.BACKGROUND)

    # More rounds than a job has attempts: a round that ends is not a failure.
    assert order == ["detect", "tags"] + ["detect"] * (frame_count - 1)

    with unit_of_work(session_factory) as session:
        assert session.get_one(Trial, trial.id).status == trials.FINISHED
        assert all(frame.checked for frame in session.query(TrialFrame))
