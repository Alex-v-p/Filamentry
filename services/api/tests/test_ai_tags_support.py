"""An AI node that answers per model, for the tests of suggested tags. Holds no tests itself."""

import json
from collections.abc import Callable, Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai import jobs as ai_jobs
from filamentry.ai import service
from filamentry.ai.providers import fake
from filamentry.ai.providers.base import AiError, ChatRequest
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import JobRegistry, run_next_job
from filamentry.library import service as library
from filamentry.library.contracts import Filament, NewModel
from tests.test_ai_fakes import use_fake_ai

API = "/api/v1"

type Factory = sessionmaker[Session]


class TagNode:
    """``tags`` holds per name of a model what the AI suggests, or how it fails."""

    def __init__(self, factory: Factory, client: TestClient, patch: pytest.MonkeyPatch) -> None:
        use_fake_ai(patch)
        self.factory = factory
        self.client = client
        self.tags: dict[str, Sequence[str] | AiError] = {}
        self.descriptions: list[str | None] = []
        self.requests: list[ChatRequest] = []
        # Called before an answer, with the name of the model.
        self.meanwhile: Callable[[str], None] = lambda name: None
        patch.setattr(fake.FakeProvider, "chat", self._chat)

    def _chat(self, request: ChatRequest, **_: Any) -> str:
        self.requests.append(request)
        name = request.data["name"]
        self.meanwhile(name)

        if request.task == "summary":
            return json.dumps({"description": self.descriptions.pop(0)})

        found = self.tags.get(name, ())

        if isinstance(found, AiError):
            raise found

        return json.dumps({"tags": [{"tag": tag, "evidence": ["name"]} for tag in found]})

    # ── The library ─────────────────────────────────────────────────────────────────────────────
    def add(self, name: str, *, colours: Sequence[str] = (), **values: Any) -> UUID:
        """With ``colours`` the rules have something to say: PETG, and how many colours."""
        with unit_of_work(self.factory) as session:
            model_id = library.create_model(session, OWNER, NewModel(name, **values)).model_id
            filaments = [Filament("PETG", colour) for colour in colours]
            library.record_filaments(session, model_id, filaments)

            return model_id

    def own_tags(self, model_id: UUID) -> list[str]:
        with self.factory() as session:
            return list(library.model_context(session, model_id).tags)

    def add_tag(self, model_id: UUID, tag: str) -> None:
        with unit_of_work(self.factory) as session:
            library.add_tag(session, OWNER, model_id, tag)

    def remove_tag(self, model_id: UUID, tag: str) -> None:
        with unit_of_work(self.factory) as session:
            library.remove_tag(session, OWNER, model_id, tag)

    def keep_own_tags(self, model_id: UUID, is_on: bool = True) -> None:
        with unit_of_work(self.factory) as session:
            library.set_own_tags_only(session, OWNER, model_id, is_on)

    # ── Asking and deciding ─────────────────────────────────────────────────────────────────────
    def set_controls(self, **values: bool) -> None:
        with unit_of_work(self.factory) as session:
            for name, value in values.items():
                setattr(service.controls(session), name, value)

    def run_jobs(self) -> None:
        registry = JobRegistry()
        ai_jobs.register(registry)

        while run_next_job(self.factory, registry):
            pass

    def post(self, path: str, body: Any = None, *, key: str | None = None) -> Any:
        answer = self.client.post(
            f"{API}/ai{path}", json=body, headers={"Idempotency-Key": key or str(uuid4())}
        )
        assert answer.status_code == 200, answer.text

        return answer.json()

    def ask(self, *model_ids: UUID, rules: bool = False, ai: bool = True) -> Any:
        """Asks and waits for the answer."""
        body = {
            "model_ids": [str(one) for one in model_ids] or None,
            "with_rules": rules,
            "with_ai": ai,
        }
        started = self.post("/tag-runs", body)
        self.run_jobs()

        return started

    def page(self, show: str = "review") -> Any:
        answer = self.client.get(f"{API}/ai/tag-suggestions", params={"show": show})
        assert answer.status_code == 200, answer.text

        return answer.json()

    def listed(self, show: str = "review") -> dict[str, dict[str, Any]]:
        """By their tag, of all models."""
        return {
            one["tag"]: one for model in self.page(show)["items"] for one in model["suggestions"]
        }

    def decide(self, suggestion: Any, decision: str, tag: str | None = None) -> Any:
        """One decision, with its result."""
        suggestion_id = suggestion["id"] if isinstance(suggestion, dict) else str(suggestion)
        one = {"suggestion_id": suggestion_id, "decision": decision, "tag": tag}
        (result,) = self.post("/tag-suggestions/decide", {"decisions": [one]})["results"]

        return result


@pytest.fixture
def node(session_factory: Factory, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> TagNode:
    return TagNode(session_factory, client, monkeypatch)
