"""The demo at 18:16 with a node that answers what a test tells it to. Holds no tests.

No request leaves: the only provider is replaced, and every request to it is kept to look at.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai.providers.base import AiError, ChatRequest
from filamentry.ai.providers.openai_compatible import OpenAiCompatibleProvider
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from filamentry.core.settings import get_settings
from filamentry.demo.seed import load_demo
from filamentry.library import service as library
from filamentry.library.contracts import LibraryQuery
from tests.test_ai_fakes import run_jobs
from tests.test_catalogue_demo import recorded_step, start_label

Factory = sessionmaker[Session]
API = "/api/v1/ai"

type NodeReply = dict[str, Any] | AiError | Callable[[ChatRequest], dict[str, Any]]


class Node:
    """The owner's node. ``choice`` answers which kind of question it is, ``texts`` one after the
    other what it writes."""

    def __init__(self, patch: pytest.MonkeyPatch) -> None:
        self.requests: list[ChatRequest] = []
        self.choice: NodeReply = {"intent": "not_about_the_app"}
        self.texts: list[dict[str, Any]] = []
        node = self

        def chat(_: OpenAiCompatibleProvider, request: ChatRequest, **options: Any) -> str:
            node.requests.append(request)

            if request.task == "answer":
                return json.dumps(node.texts.pop(0))

            if isinstance(node.choice, AiError):
                raise node.choice

            reply = node.choice(request) if callable(node.choice) else node.choice

            return json.dumps(reply)

        patch.setattr(OpenAiCompatibleProvider, "chat", chat)
        patch.setenv("FILAMENTRY_AI_PROVIDER", "openai_compatible")
        patch.setenv("FILAMENTRY_AI_BASE_URL", "http://127.0.0.1:9/v1")
        patch.setenv("FILAMENTRY_AI_TEXT_MODEL", "text-1")
        get_settings.cache_clear()

    def chooses(self, intent: str, **args: Any) -> None:
        self.choice = {"intent": intent, "args": args}


@dataclass
class Demo:
    factory: Factory
    client: TestClient
    printer_id: UUID

    def model(self, name: str) -> UUID:
        with unit_of_work(self.factory) as session:
            ids = library.ranked_models(session, LibraryQuery(include_archived=True)).model_ids

            return next(one.id for one in library.model_summaries(session, ids) if one.name == name)

    def ask(self, question: str, **more: Any) -> dict[str, Any]:
        """Asked, answered by the worker, and read again."""
        started = self.client.post(f"{API}/questions", json={"question": question, **more})
        assert started.status_code == 200, started.json()
        run_jobs(self.factory, Lane.ASK)

        return self.read(started.json()["run_id"])

    def read(self, run_id: str) -> dict[str, Any]:
        answer: dict[str, Any] = self.client.get(f"{API}/questions/{run_id}").json()

        return answer


def load(factory: Factory, client: TestClient, patch: pytest.MonkeyPatch) -> Demo:
    patch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
    get_settings.cache_clear()

    with unit_of_work(factory) as session:
        load_demo(session)
        printer_id = recorded_step(session).id
        start_label(session, printer_id)

    return Demo(factory, client, printer_id)


def plain(line: list[dict[str, Any]]) -> str:
    """As the page would read it, a spool with its code."""
    words = []

    for part in line:
        if part["type"] == "text":
            words.append(part["text"])
        elif part["type"] == "value":
            unit = {"grams": " g", "millimetres": " mm"}.get(part["kind"], "")
            words.append(f"{part['value']}{unit}")
        else:
            words.append(" ".join(one for one in (part["name"], part["code"]) if one))

    return "".join(words)


def text_of(answer: dict[str, Any]) -> str:
    lines = [answer["title"], *answer["sentences"], *(one["line"] for one in answer["warnings"])]

    return " ".join(plain(line) for line in lines)
