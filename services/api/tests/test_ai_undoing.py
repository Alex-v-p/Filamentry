"""Undoing the AI settings from the history (D9, "Undo" and criterion 51)."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from filamentry.activity.contracts import CHANGED_SINCE, OWNER, ActivityEvent, UndoRule
from filamentry.activity.sentences import moment
from filamentry.ai import service
from filamentry.ai.contracts import ProposalStatus
from filamentry.ai.models import Run
from filamentry.ai.proposals import get as get_proposal
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Job
from tests.test_activity_history_support import ACTIVITY, Factory, ask, entry, record
from tests.test_ai_history_support import clip, proposal_of, suggest
from tests.test_library_api import create

pytestmark = pytest.mark.postgres
__all__ = ["clip"]

CONTROLS = "/api/v1/ai/controls"
SWITCH = "auto_accept_tags"


def _controls(client: TestClient) -> dict[str, Any]:
    controls: dict[str, Any] = client.get(CONTROLS).json()

    return controls


def _save(client: TestClient, **changes: Any) -> str:
    """Saves as the settings page does, and returns the entry about it."""
    answer = client.put(CONTROLS, json={**_controls(client), **changes})
    assert answer.status_code == 200, answer.text

    return str(ask(client, action="ai.controls_changed")["items"][0]["id"])


def _undo(client: TestClient, event_id: str, key: str | None = None) -> Any:
    headers = {"Idempotency-Key": key or str(uuid4())}

    return client.post(f"{ACTIVITY}/{event_id}/undo", headers=headers)


def _undone(client: TestClient, event_id: str) -> str:
    """The entry about undoing this one, which says what the preview said."""
    preview = ask(client, f"/{event_id}/undo")
    done = _undo(client, event_id)
    assert done.status_code == 200, done.text
    assert {name: done.json()[name] for name in preview} == preview

    return str(done.json()["event_id"])


def _undoes(client: TestClient, event_id: str) -> str:
    occurred_at = datetime.fromisoformat(entry(client, UUID(event_id))["occurred_at"])

    return f"Undoes the entry of {moment(occurred_at)}."


def _refused(client: TestClient, event_id: str) -> dict[str, Any]:
    """The preview and the undo give the same reason."""
    preview = client.get(f"{ACTIVITY}/{event_id}/undo")
    refused = _undo(client, event_id)
    assert (preview.status_code, refused.status_code) == (409, 409)
    assert preview.json()["code"] == refused.json()["code"]
    assert preview.json()["context"] == refused.json()["context"]

    problem: dict[str, Any] = refused.json()

    return problem


# --- Settings -------------------------------------------------------------------------------------


def test_the_switch_goes_back_and_can_be_put_back(client: TestClient) -> None:
    turned_on = _save(client, auto_accept_tags=True)
    assert entry(client, UUID(turned_on))["undo"]["availability"] == "possible"

    undone = _undone(client, turned_on)

    assert _controls(client)[SWITCH] is False
    shown = entry(client, UUID(undone))
    assert shown["actor_type"] == "owner"
    assert shown["topic"] == "settings"
    assert shown["changes"] == {SWITCH: {"from": True, "to": False}}
    assert shown["summary"] == (
        'Undid: Turned "Accept AI tags by themselves" on\n'
        f"On to off. Tags that were added before stay. {_undoes(client, turned_on)}"
    )
    first = entry(client, UUID(turned_on))
    assert (first["result"], first["undo"]["by_event_id"]) == ("undone", undone)

    put_back = _undone(client, undone)

    assert _controls(client)[SWITCH] is True
    assert entry(client, UUID(put_back))["summary"] == (
        f'Put back: Turned "Accept AI tags by themselves" on\nOff to on. {_undoes(client, undone)}'
    )
    assert entry(client, UUID(turned_on))["undo"]["availability"] == "possible"


def test_a_preview_changes_nothing(client: TestClient) -> None:
    saved = _save(client, auto_accept_tags=True)
    before, entries = _controls(client), ask(client)["total"]

    assert ask(client, f"/{saved}/undo")["changes"] == {SWITCH: {"from": True, "to": False}}
    assert (_controls(client), ask(client)["total"]) == (before, entries)


def test_one_save_is_undone_as_a_whole(client: TestClient) -> None:
    before = _controls(client)
    saved = _save(client, queue_limit=60, detection_sensitivity="high", auto_generate=True)

    undone = _undone(client, saved)

    after = _controls(client)
    assert after["version"] > before["version"]
    assert {**after, "version": before["version"]} == before
    detail = entry(client, UUID(undone))["summary"].partition("\n")[2]
    assert "Waiting jobs 60 to 50." in detail
    assert "Sensitivity High to Medium." in detail
    assert "Suggest tags for new models on to off." in detail


def test_one_value_that_changed_since_refuses_the_whole_undo(client: TestClient) -> None:
    both = _save(client, queue_limit=60, auto_generate=True)
    newer = _save(client, queue_limit=70)

    problem = _refused(client, both)

    assert problem["code"] == "cannot_be_undone"
    assert problem["context"]["reason"] == CHANGED_SINCE
    assert problem["context"]["by_event_id"] == newer
    assert problem["context"]["newer_changes"] == {"queue_limit": {"from": 60, "to": 70}}
    assert (_controls(client)["queue_limit"], _controls(client)["auto_generate"]) == (70, True)

    # Undoing the newer one brings back what the first one had set.
    _undone(client, newer)
    _undone(client, both)
    assert (_controls(client)["queue_limit"], _controls(client)["auto_generate"]) == (50, False)


def test_a_change_without_an_entry_is_seen_too(
    client: TestClient, session_factory: Factory
) -> None:
    both = _save(client, queue_limit=60, auto_generate=True)

    with unit_of_work(session_factory) as session:
        service.controls(session, lock=True).queue_limit = 70

    problem = _refused(client, both)

    assert problem["context"]["reason"] == CHANGED_SINCE
    assert problem["context"]["newer_changes"] == {"queue_limit": {"from": 60, "to": 70}}
    assert _controls(client)["auto_generate"] is True
    assert ask(client, action="ai.controls_undone")["total"] == 0


def test_the_same_key_twice_makes_one_undo(client: TestClient) -> None:
    saved, key = _save(client, auto_accept_tags=True), str(uuid4())

    first, repeat = _undo(client, saved, key), _undo(client, saved, key)

    assert (first.status_code, repeat.status_code) == (200, 200)
    assert repeat.json() == first.json()
    assert ask(client, action="ai.controls_undone")["total"] == 1
    assert _controls(client)[SWITCH] is False
    assert _refused(client, saved)["code"] == "already_undone"


def test_a_page_that_was_open_before_the_undo_does_not_overwrite_it(client: TestClient) -> None:
    saved = _save(client, auto_accept_tags=True)
    old_page = _controls(client)
    _undone(client, saved)

    late = client.put(CONTROLS, json={**old_page, "queue_limit": 60})

    assert (late.status_code, late.json()["code"]) == (409, "changed_elsewhere")


def test_the_demo_entry_about_the_switch_has_no_undo(
    client: TestClient, session_factory: Factory
) -> None:
    """Criterion 51: the setting itself is the owner's."""
    [sample] = record(
        session_factory,
        ActivityEvent(
            OWNER,
            "ai.controls_changed",
            "ai_controls",
            None,
            'Turned "Accept AI tags by themselves" on',
            changes={SWITCH: {"from": False, "to": True}},
            sample=True,
            undo=UndoRule(possible=True),
        ),
    )
    _save(client, auto_accept_tags=True)

    assert _refused(client, str(sample))["context"]["reason"] == "sample_entry"
    assert _controls(client)[SWITCH] is True


def test_undoing_a_setting_starts_no_ai_run(client: TestClient, session_factory: Factory) -> None:
    create(client, "Cable comb")
    _save(client, auto_generate=True, auto_accept_tags=True)
    turned_off = _save(client, enabled=False, auto_generate=False)

    def work() -> tuple[int | None, int | None]:
        with session_factory() as session:
            return (
                session.scalar(select(func.count()).select_from(Run)),
                session.scalar(select(func.count()).select_from(Job)),
            )

    before = work()
    _undone(client, turned_off)

    assert (_controls(client)["enabled"], _controls(client)["auto_generate"]) == (True, True)
    assert work() == before


def test_the_preview_reads_as_the_settings_page_does(client: TestClient) -> None:
    one = _save(client, detection_sensitivity="high")
    assert ask(client, f"/{one}/undo")["facts"] == {"detail": "High to Medium."}

    several = _save(client, queue_limit=60, auto_accept_tags=True)
    detail = ask(client, f"/{several}/undo")["facts"]["detail"]
    assert "Waiting jobs 60 to 50." in detail
    assert "Accept AI tags by themselves on to off." in detail


def test_a_refusal_names_the_setting_and_its_newer_value(
    client: TestClient, session_factory: Factory
) -> None:
    both = _save(client, queue_limit=60, auto_generate=True)
    _save(client, auto_generate=False)
    assert _refused(client, both)["context"]["newer_detail"] == (
        "Suggest tags for new models on to off."
    )

    # Also when no entry says so.
    waiting = _save(client, queue_limit=70)

    with unit_of_work(session_factory) as session:
        service.controls(session, lock=True).queue_limit = 80

    assert _refused(client, waiting)["context"]["newer_detail"] == "Waiting jobs 70 to 80."


# --- A tag that AI added by itself ----------------------------------------------------------------


def test_a_tag_that_ai_added_by_the_older_route_goes_too(
    client: TestClient, session_factory: Factory, clip: UUID
) -> None:
    """The newer ones can also be put back: see ``test_ai_tags_automatic.py``."""
    _save(client, auto_accept_tags=True)
    suggest(session_factory, clip)
    [added] = ask(client, action="ai.proposal_accepted")["items"]

    assert added["actor_type"] == "ai"
    proposal_id = proposal_of(session_factory, clip)

    # The preview takes nothing away.
    assert client.get(f"{ACTIVITY}/{added['id']}/undo").status_code == 200

    with session_factory() as session:
        assert get_proposal(session, proposal_id).status == ProposalStatus.ACCEPTED

    _undone(client, added["id"])

    with session_factory() as session:
        assert get_proposal(session, proposal_id).status == ProposalStatus.UNDONE

    assert _refused(client, added["id"])["context"]["reason"] == "already_undone"
