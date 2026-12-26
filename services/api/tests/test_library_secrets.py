"""The library's answers and its history hold no password, cookie, code or address (A29)."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.auth.dependencies import SESSION_COOKIE
from filamentry.core.settings import get_settings
from filamentry.main import create_app
from filamentry.printer.config import get_printer_settings
from tests.conftest import SavingClient

pytestmark = pytest.mark.postgres

BASE = "/api/v1/library"
SETUP_CODE = "synthetic-setup-code"
PASSWORD = "synthetic-password"

CONFIGURED = {
    "FILAMENTRY_AUTH_SETUP_TOKEN": SETUP_CODE,
    "FILAMENTRY_CC2_HOST": "printer.internal.test",
    "FILAMENTRY_CC2_ACCESS_CODE": "synthetic-access-code",
    "FILAMENTRY_PRINTER_CC2_SERIAL": "SYNTHETIC-SERIAL",
    "FILAMENTRY_AI_BASE_URL": "http://ai.internal.test/v1",
    "FILAMENTRY_AI_API_KEY": "synthetic-ai-key",
}


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")

    for name, value in CONFIGURED.items():
        monkeypatch.setenv(name, value)

    get_settings.cache_clear()
    get_printer_settings.cache_clear()
    yield
    get_printer_settings.cache_clear()


@pytest.mark.usefixtures("configured")
def test_search_and_history_of_the_library_hold_no_secret(
    session_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG", logger="filamentry")

    device = SavingClient(
        create_app(), base_url="https://testserver", headers={"Origin": "https://testserver"}
    )

    with device:
        answer = device.post(
            "/api/v1/auth/setup", json={"setup_token": SETUP_CODE, "password": PASSWORD}
        )
        device.headers["X-CSRF-Token"] = answer.json()["csrf_token"]
        cookie = device.cookies[SESSION_COOKIE]
        written = _use_the_library(device)

    assert "Comb" in written

    for secret in (PASSWORD, cookie, *CONFIGURED.values()):
        assert secret not in written
        assert secret not in caplog.text


def _use_the_library(device: TestClient) -> str:
    """Adds, changes, undoes and searches, and returns every answer about it."""
    created = device.post(f"{BASE}/models", json={"name": "Comb", "tags": ["cable"]})
    model_id = created.json()["model_id"]
    tagged = device.post(
        f"{BASE}/bulk/tags", json={"model_ids": [model_id], "add": ["desk"], "remove": []}
    )
    undone = device.post(f"{BASE}/undo/{tagged.json()['event_id']}")
    device.post(f"{BASE}/recent-searches", json={"text": "comb"})
    answers = [created, tagged, undone]

    for path in (
        f"{BASE}/models?text=comb",
        f"{BASE}/models/{model_id}",
        f"{BASE}/suggestions?text=com",
        f"{BASE}/near-misses?text=combs",
        f"{BASE}/choices",
        f"{BASE}/recent-searches",
        f"{BASE}/tags",
        "/api/v1/activity",
        f"/api/v1/activity/{tagged.json()['event_id']}",
    ):
        answers.append(device.get(path))

    for answer in answers:
        assert answer.is_success, answer.text

    return "\n".join(answer.text for answer in answers)
