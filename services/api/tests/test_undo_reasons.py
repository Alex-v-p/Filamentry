"""Why a weighing can't be undone, with what the page names (D9, "Other reasons", criterion 62)."""

from datetime import datetime
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from filamentry.activity.contracts import OWNER, ActivityEvent
from tests.filament_scene import enclosure_scene, follow
from tests.test_activity_history_support import ACTIVITY, Factory, ask, entry, record
from tests.test_planner_settings_support import DATES, away, saved

pytestmark = pytest.mark.postgres


@pytest.fixture
def spool_id(session_factory: Factory, monkeypatch: pytest.MonkeyPatch) -> str:
    follow(monkeypatch)

    with session_factory.begin() as session:
        return str(enclosure_scene(session).spools["Black B"])


def _weigh(client: TestClient, spool_id: str, gross_g: str) -> UUID:
    saved = client.post(f"/api/v1/filament/spools/{spool_id}/weigh-ins", json={"gross_g": gross_g})
    assert saved.status_code == 201, saved.text

    return UUID(ask(client, action="spool.weighed")["items"][0]["id"])


def _undo(client: TestClient, event_id: UUID) -> None:
    done = client.post(f"{ACTIVITY}/{event_id}/undo")
    assert done.status_code == 200, done.text


def _shown_and_refused(client: TestClient, event_id: UUID) -> dict[str, Any]:
    """The row says the same as the answer to pressing Undo on a page that was open."""
    shown: dict[str, Any] = entry(client, event_id)["undo"]
    refused = client.post(f"{ACTIVITY}/{event_id}/undo")
    assert (refused.status_code, refused.json()["code"]) == (409, "cannot_be_undone")

    context = refused.json()["context"]
    assert (context["reason"], context["by_event_id"]) == (shown["reason"], shown["by_event_id"])

    for name in ("by_occurred_at", "by_measured_at"):
        assert _instant(context[name]) == _instant(shown[name])

    return shown


def _instant(text: str | None) -> datetime | None:
    return None if text is None else datetime.fromisoformat(text)


def test_a_newer_weight_is_named_with_its_time_until_it_is_undone(
    client: TestClient, spool_id: str
) -> None:
    first, second = _weigh(client, spool_id, "356"), _weigh(client, spool_id, "352")

    undo = _shown_and_refused(client, first)

    assert (undo["reason"], undo["by_event_id"]) == ("newer_weighing", str(second))
    newer = entry(client, second)
    assert _instant(undo["by_measured_at"]) == _instant(newer["facts"]["measured_at"])
    # The page takes the name of the spool from the entry itself.
    assert [item["name"] for item in newer["items"] if item["id"] == spool_id] == ["Black B"]

    _undo(client, second)

    assert entry(client, first)["undo"]["availability"] == "possible"


def test_a_corrected_weighing_names_the_correction_and_an_older_one_the_newer_weight(
    client: TestClient, spool_id: str
) -> None:
    first, second = _weigh(client, spool_id, "356"), _weigh(client, spool_id, "352")
    saved = client.put(f"/api/v1/spools/{spool_id}/tare", json={"tare_g": "200"})
    assert saved.status_code == 200, saved.text
    [correction] = ask(client, action="spool.tare_corrected")["items"]

    corrected = _shown_and_refused(client, second)
    assert (corrected["reason"], corrected["by_event_id"]) == ("corrected", correction["id"])
    assert _instant(corrected["by_occurred_at"]) == _instant(correction["occurred_at"])

    older = _shown_and_refused(client, first)
    assert (older["reason"], older["by_event_id"]) == ("newer_weighing", str(second))

    _undo(client, UUID(correction["id"]))

    assert entry(client, second)["undo"]["availability"] == "possible"


def test_a_refused_undo_of_settings_names_the_setting_and_its_newer_value(
    client: TestClient,
) -> None:
    saved(client, swap_time_s=1200, extra_percent="10")
    [both] = ask(client, action="settings.changed")["items"]
    saved(client, swap_time_s=1500)

    refused = client.post(f"{ACTIVITY}/{both['id']}/undo").json()

    assert refused["context"]["reason"] == "changed_since"
    assert refused["context"]["newer_detail"] == "Time for a swap 20 min to 25 min."


def test_a_refused_undo_of_dates_says_what_became_of_them(client: TestClient) -> None:
    dates = client.post(DATES, json=away(5, 6)).json()
    [added] = ask(client, action="dates.added")["items"]
    client.delete(f"{DATES}/{dates['id']}", params={"version": dates["version"]})

    refused = client.post(f"{ACTIVITY}/{added['id']}/undo").json()

    assert refused["context"]["reason"] == "changed_since"
    assert refused["context"]["newer_detail"] == "Removed."


def test_a_suggested_tag_without_its_fact_leaves_the_history_readable(
    client: TestClient, session_factory: Factory
) -> None:
    [old] = record(
        session_factory,
        ActivityEvent(OWNER, "tag.suggested", "model", None, "Synthetic entry"),
    )

    assert entry(client, old)["is_waiting"] is False
