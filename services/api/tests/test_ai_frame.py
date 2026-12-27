"""What the parts of ``ai`` share before they are built: honest routes, turns and embeddings."""

from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from filamentry.ai import routes_ask, turns
from filamentry.ai.contracts import DetectionKind, TrialLabel
from filamentry.ai.pictures import KEPT_FOLDERS, PictureOrigin
from filamentry.ai.providers.base import AiProvider, NotConfigured
from filamentry.ai.providers.fake import FakeProvider
from filamentry.ai.providers.openai_compatible import OpenAiCompatibleProvider
from filamentry.ai.schemas_trials import AddedPictures
from filamentry.ai.trial_figures import Fine
from filamentry.alerts.contracts import AlertPictureOrigin
from filamentry.core import idempotency
from filamentry.core.clock import utc_now
from filamentry.core.settings import Settings

API = "/api/v1"
AN_ID = uuid4()


@pytest.mark.postgres
@pytest.mark.parametrize(
    "path",
    [
        "/ai/settings",
        "/ai/latest-runs",
        f"/ai/runs/{AN_ID}/details",
        f"/ai/questions/{AN_ID}",
        f"/ai/changes/{AN_ID}",
        "/ai/tag-suggestions",
        "/ai/tag-runs/preview",
        f"/ai/models/{AN_ID}/suggestions",
        "/ai/meaning?q=wires",
        "/ai/detection/page",
        f"/ai/detection/prints/{AN_ID}",
        "/ai/saved-prints",
        "/ai/trial",
        f"/ai/trial/{AN_ID}/pictures",
        f"/ai/trial/{AN_ID}/mistakes?sensitivity=normal",
    ],
)
def test_a_part_that_is_not_built_says_so(client: TestClient, path: str) -> None:
    answer = client.get(f"{API}{path}")

    assert (answer.status_code, answer.json()["code"]) == (501, "not_built_yet")


@pytest.mark.postgres
@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/ai/questions", {"question": "Which version fit?"}),
        (f"/ai/changes/{AN_ID}/panels/close", {"panel_id": str(AN_ID)}),
        ("/ai/tag-runs", {"model_ids": None, "with_rules": True, "with_ai": False}),
        ("/ai/saved-prints", {"last_day": "2026-02-01"}),
        (f"/ai/trial/{AN_ID}/run", None),
        ("/alerts/marks", {"items": [{"id": str(AN_ID), "periods": 1}], "seen": True}),
    ],
)
def test_a_save_that_is_not_built_says_so_too(
    client: TestClient, path: str, body: dict[str, object] | None
) -> None:
    answer = client.post(f"{API}{path}", json=body)

    assert (answer.status_code, answer.json()["code"]) == (501, "not_built_yet")


@pytest.mark.postgres
@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/ai/questions", {"question": "Which version fit?"}),
        (f"/ai/questions/{AN_ID}/cancel", None),
    ],
)
def test_a_save_about_a_question_stores_no_text_of_it(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    body: dict[str, object] | None,
) -> None:
    """Stored results are never deleted, and a question is kept for 30 days only."""
    stored_fields: list[set[str]] = []
    run_once = idempotency.run_once

    def noting_what_is_stored(*args: Any, **options: Any) -> Any:
        stored_fields.append(set(options["result_type"].model_fields))

        return run_once(*args, **options)

    # ``change_once`` finds it in its own module, the routes under their own name.
    monkeypatch.setattr(idempotency, "run_once", noting_what_is_stored)
    monkeypatch.setattr(routes_ask, "run_once", noting_what_is_stored)

    client.post(f"{API}{path}", json=body)

    assert len(stored_fields) == 1
    assert stored_fields[0] <= {"run_id"}


def test_pictures_that_were_added_are_named_for_undo() -> None:
    picture_id = uuid4()
    answer = AddedPictures.model_validate(
        {"added": 1, "already_there": 0, "skipped": [], "picture_ids": [picture_id]}
    )

    assert answer.model_dump()["picture_ids"] == [picture_id]


@pytest.fixture(params=["fake", "openai_compatible"])
def provider(request: pytest.FixtureRequest) -> Iterator[AiProvider]:
    if request.param == "fake":
        yield FakeProvider()
    else:
        yield OpenAiCompatibleProvider(Settings())


def test_no_provider_makes_up_embeddings(provider: AiProvider) -> None:
    assert provider.embedding_model_name() is None

    with pytest.raises(NotConfigured):
        provider.embeddings(["cable"], timeout_s=5, checkpoint=lambda: None)


def test_every_turn_is_given_at_once_for_now() -> None:
    until = utc_now() + timedelta(seconds=5)

    given = []

    with (
        turns.turn(turns.Queue.BACKGROUND, until=until),
        turns.turn(turns.Queue.QUESTIONS, until=until),
    ):
        given.append("both")

    assert given == ["both"]


def test_a_picture_of_an_alert_keeps_its_origin_in_a_trial() -> None:
    assert {origin.value for origin in AlertPictureOrigin} < {one.value for one in PictureOrigin}
    assert len(set(KEPT_FOLDERS)) == 3


def test_a_label_names_every_kind_of_problem_and_nothing_wrong() -> None:
    assert {label.value for label in TrialLabel} == {*DetectionKind, *Fine}
