"""One request for tags is one run: what it stores, what a failure leaves, and new models."""

from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import select

from filamentry.activity.contracts import OWNER
from filamentry.ai import library_port, run_details, service, suggestions
from filamentry.ai.contracts import AiState
from filamentry.ai.models import Run, Suggestion
from filamentry.ai.providers import fake
from filamentry.ai.providers.base import AiError, InvalidReply, Picture, TimedOut, Unreachable
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from tests.demo_loaded import demo_counts_as_loaded
from tests.test_ai_tags_support import TagNode, node
from tests.test_library_page_support import Sleeve

pytestmark = pytest.mark.postgres
__all__ = ["node"]


def _runs(node: TagNode) -> list[Run]:
    with node.factory() as session:
        return list(session.scalars(select(Run).order_by(Run.created_at)))


# ── AI off ──────────────────────────────────────────────────────────────────────────────────────
def test_rules_work_without_ai_and_nothing_is_asked(
    node: TagNode, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D8, criterion 8."""
    model_id = node.add("Label", colours=("Black", "White"))
    monkeypatch.setenv("FILAMENTRY_AI_PROVIDER", "off")
    get_settings.cache_clear()

    # Both are ticked at first use; AI that isn't there is no refusal then.
    started = node.ask(model_id, rules=True)
    assert (started["from_rules"], started["run"]) == (2, None)
    node.decide(node.listed()["PETG"], "accept")
    assert node.own_tags(model_id) == ["PETG"]
    assert (node.requests, _runs(node)) == ([], [])

    only_ai = {"model_ids": [str(model_id)], "with_rules": False, "with_ai": True}
    refused = node.client.post("/api/v1/ai/tag-runs", json=only_ai)
    assert refused.status_code == 503


def test_size_and_unit_come_from_the_newest_revision(node: TagNode) -> None:
    with unit_of_work(node.factory) as session:
        sleeve = Sleeve(session, "a", "b")
        sleeve.attach("a", "a.stl", (250, 10, 10), unit="mm")
        sleeve.attach("b", "b.stl", (25, 27, 12))

    node.ask(sleeve.id, rules=True, ai=False)
    small = node.listed()["small"]

    assert "large" not in node.listed()
    assert [part.get("text") or part["value"] for part in small["reason"]] == [
        "Longest side is ",
        "27",
        ", assumed mm",
    ]


# ── What a run stores ───────────────────────────────────────────────────────────────────────────
def test_a_rule_stays_before_ai_and_known_tags_are_left_out(node: TagNode) -> None:
    node.tags = {"Clip": ["petg", "Desk", "wall mount", "wallmount"]}
    model_id = node.add("Clip", colours=("Black",), tags=("desk",))
    node.ask(model_id, rules=True)

    assert {tag: one["maker"] for tag, one in node.listed().items()} == {
        "PETG": "rule",
        "wall mount": "ai",
    }

    # A rule that comes later takes the place of AI that said the same.
    node.tags = {"Tray": ["petg"]}
    tray = node.add("Tray", colours=("Black",))
    node.ask(tray)
    assert node.listed()["petg"]["maker"] == "ai"
    node.ask(tray, rules=True, ai=False)
    assert "petg" not in node.listed()


@pytest.mark.parametrize("adds_by_itself", [False, True])
def test_a_tag_with_a_number_that_the_model_hasnt_is_dropped(
    node: TagNode, adds_by_itself: bool
) -> None:
    node.set_controls(auto_accept_tags=adds_by_itself)
    node.tags = {"Comb, 7 slots": ["9 slots", "three parts", "7 slots"]}
    model_id = node.add("Comb, 7 slots")
    node.ask(model_id)

    assert node.listed("added" if adds_by_itself else "review").keys() == {"7 slots"}


def test_a_new_run_replaces_only_the_open_ai_suggestions(node: TagNode) -> None:
    node.tags = {"Tray": ["box", "storage"]}
    model_id = node.add("Tray", colours=("Black",))
    node.ask(model_id, rules=True)
    node.decide(node.listed()["storage"], "accept")
    node.tags = {"Tray": ["desk"]}
    node.ask(model_id)

    assert node.listed().keys() == {"PETG", "desk"}
    assert node.own_tags(model_id) == ["storage"]


@pytest.mark.parametrize(
    ("failure", "asked"), [(Unreachable("asleep"), 4), (InvalidReply("nonsense"), 8)]
)
def test_what_a_run_did_not_finish_keeps_its_suggestions(
    node: TagNode, failure: AiError, asked: int
) -> None:
    """D8, criterion 16."""
    names = [f"Clip {letter}" for letter in "abcdefgh"]
    models = [node.add(name) for name in names]
    node.tags = {key: ["old"] for key in names}
    node.ask(*models)
    before = len(node.requests)
    node.tags = {**{key: ["new"] for key in names}, **dict.fromkeys(names[3:], failure)}
    node.ask(*models)

    assert len(node.requests) - before == asked
    by_model = {one["model_name"]: one["suggestions"][0]["tag"] for one in node.page()["items"]}
    assert by_model == {**dict.fromkeys(names[:3], "new"), **dict.fromkeys(names[3:], "old")}

    # "AI stopped after 3 of 8 models", until it goes on.
    run = node.page()["run"]
    assert (run["done"], run["total"], run["button"]) == (3, 8, "continue")
    node.tags = {key: ["new"] for key in names}

    with unit_of_work(node.factory) as session:
        service.store_health(session, AiState.READY, None)

    node.post(f"/runs/{run['id']}/continue")
    node.run_jobs()
    assert node.page()["run"] is None
    assert {one["suggestions"][0]["tag"] for one in node.page()["items"]} == {"new"}


def test_a_cancelled_run_leaves_the_model_it_was_busy_with(node: TagNode) -> None:
    node.tags = {"Clip a": ["old"], "Clip b": ["old"]}
    models = [node.add("Clip a"), node.add("Clip b")]
    node.ask(*models)
    node.tags = {"Clip a": ["new"], "Clip b": ["new"]}

    def cancel(name: str) -> None:
        if name == "Clip b":
            run_id = node.page()["run"]["id"]
            node.post(f"/runs/{run_id}/cancel")

    node.meanwhile = cancel
    node.ask(*models)

    by_model = {one["model_name"]: one["suggestions"][0]["tag"] for one in node.page()["items"]}
    assert by_model == {"Clip a": "new", "Clip b": "old"}
    # His own cancelling asks for nothing.
    assert node.page()["run"] is None


def test_one_slow_model_is_the_only_one_not_done(node: TagNode) -> None:
    """D8, criterion 27."""
    names = [f"Clip {letter}" for letter in "abcdefgh"]
    models = [node.add(name) for name in names]
    node.tags = {**{key: ["clip"] for key in names}, "Clip c": TimedOut("slow")}
    node.ask(*models)
    run = node.page()["run"]

    assert (run["done"], run["total"], run["status"]) == (7, 8, "succeeded")


def test_a_model_that_changed_during_the_answer_gets_older_data(node: TagNode) -> None:
    node.tags = {"Clip": ["wall"]}
    model_id = node.add("Clip")
    node.meanwhile = lambda name: node.add_tag(model_id, "desk")
    node.ask(model_id)

    assert node.listed()["wall"]["changed_since"] == "tags"


def test_a_tag_refused_during_the_answer_does_not_come_back(node: TagNode) -> None:
    node.tags = {"Clip": ["wall"]}
    model_id = node.add("Clip")
    node.ask(model_id)
    waiting = node.listed()["wall"]
    node.meanwhile = lambda name: node.decide(waiting, "reject")
    node.ask(model_id)

    assert "wall" not in node.listed()


def test_the_run_keeps_ids_and_no_text(node: TagNode) -> None:
    marker = "marker-7f3a"
    node.tags = {"Clip": ["wall"]}
    model_id = node.add("Clip", notes=marker)
    node.ask(model_id)
    node.decide(node.listed()["wall"], "accept")

    assert any(marker in str(request.data) for request in node.requests)

    with node.factory() as session:
        (run,) = session.scalars(select(Run))
        (row,) = session.scalars(select(Suggestion))
        used = run_details.details(session, run.id).used
        assert marker not in f"{run.inputs} {run.request} {run.result}"
        assert marker not in f"{row.reason} {row.fingerprint}"
        assert [(one.kind, one.count) for one in used] == [("model", 1)]


def test_the_picture_goes_along_only_when_the_test_passed_for_pictures(
    node: TagNode, monkeypatch: pytest.MonkeyPatch
) -> None:
    picture = Picture("image/webp", b"synthetic")
    monkeypatch.setattr(library_port, "preview_picture", lambda *_: picture)
    model_id = node.add("Clip")
    node.ask(model_id)
    assert node.requests[-1].pictures == ()

    for outcome, pictures in (("failed", ()), ("passed", (picture,))):
        with unit_of_work(node.factory) as session:
            service.store_health(session, AiState.READY, None)
            service.store_test(session, [{"step": "pictures", "outcome": outcome}], utc_now())

        node.ask(model_id)
        assert node.requests[-1].pictures == pictures


# ── Which models ────────────────────────────────────────────────────────────────────────────────
def test_never_looked_at_leaves_out_what_is_done_archived_or_kept_to_own_tags(
    node: TagNode,
) -> None:
    done, archived, kept, waiting = (node.add(name) for name in ("Done", "Old", "Kept", "New"))
    node.ask(done)
    node.keep_own_tags(kept)

    with unit_of_work(node.factory) as session:
        library.set_archived(session, OWNER, archived, True)

    assert node.page()["never_looked_at"] == 1
    preview = node.client.get("/api/v1/ai/tag-runs/preview").json()
    assert preview["models"] == 1
    assert preview["expected_s"] >= 1
    # Rules only is no look by AI.
    node.ask(rules=True, ai=False)
    assert node.page()["never_looked_at"] == 1

    node.ask()
    assert node.requests[-1].data["name"] == "New"
    assert node.page()["never_looked_at"] == 0
    assert waiting != done


def test_a_full_queue_adds_nothing(node: TagNode) -> None:
    model_id = node.add("Clip", colours=("Black",))

    with unit_of_work(node.factory) as session:
        service.controls(session).queue_limit = 1

    body = {"model_ids": [str(model_id)], "with_rules": True, "with_ai": True}
    node.post("/tag-runs", body)
    node.decide(node.listed()["PETG"], "reject")
    before = len(node.listed("rejected"))
    refused = node.client.post("/api/v1/ai/tag-runs", json=body)

    assert (refused.status_code, refused.json()["code"]) == (429, "ai_queue_full")
    assert len(_runs(node)) == 1
    assert len(node.listed("rejected")) == before


def test_an_archived_or_unknown_model_is_refused(node: TagNode) -> None:
    model_id = node.add("Clip")

    with unit_of_work(node.factory) as session:
        library.set_archived(session, OWNER, model_id, True)

    for one in (model_id, UUID(int=1)):
        body = {"model_ids": [str(one)], "with_rules": True, "with_ai": False}
        assert node.client.post("/api/v1/ai/tag-runs", json=body).status_code == 404


# ── By itself, for new models ───────────────────────────────────────────────────────────────────
def _turn_on_for_new_models(node: TagNode) -> None:
    settings = node.client.get("/api/v1/ai/settings").json()
    saved = node.client.put("/api/v1/ai/settings", json={**settings, "tags_for_new_models": True})
    assert saved.status_code == 200, saved.text

    with unit_of_work(node.factory) as session:
        service.store_health(session, AiState.READY, None)


def _generate(node: TagNode) -> None:
    suggestions.generate_missing(node.factory)
    node.run_jobs()


def test_only_models_added_after_the_switch_get_tags_by_themselves(node: TagNode) -> None:
    node.tags = {"Old": ["old"], "New": ["new"]}
    node.add("Old", colours=("Black",))
    _generate(node)
    assert node.listed() == {}

    _turn_on_for_new_models(node)
    node.add("New", colours=("White",))
    _generate(node)
    _generate(node)

    assert {one["model_name"] for one in node.page()["items"]} == {"New"}
    assert node.listed().keys() == {"PETG", "new"}
    (run,) = _runs(node)
    assert run.started_by == "import"


def test_with_ai_off_new_models_get_rules_only(node: TagNode) -> None:
    _turn_on_for_new_models(node)
    node.add("New", colours=("White",))
    node.set_controls(enabled=False)
    _generate(node)

    assert node.listed().keys() == {"PETG"}
    assert _runs(node) == []


@pytest.mark.parametrize(
    ("failure", "is_tried_again"), [(TimedOut("slow"), True), (InvalidReply("nonsense"), False)]
)
def test_a_new_model_is_tried_again_only_when_the_failure_says_nothing_about_it(
    node: TagNode, monkeypatch: pytest.MonkeyPatch, failure: AiError, is_tried_again: bool
) -> None:
    _turn_on_for_new_models(node)
    node.tags = {"New": failure}
    node.add("New")
    _generate(node)
    _generate(node)
    assert len(_runs(node)) == 1

    later = utc_now() + timedelta(hours=1)
    monkeypatch.setattr(suggestions, "utc_now", lambda: later)
    _generate(node)
    assert len(_runs(node)) == (2 if is_tried_again else 1)


# ── The sample AI ───────────────────────────────────────────────────────────────────────────────
def test_the_sample_ai_only_looks_at_sample_models(
    node: TagNode, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D8, criterion 24."""
    monkeypatch.setenv("FILAMENTRY_AI_PROVIDER", "off")
    demo_counts_as_loaded(monkeypatch)
    get_settings.cache_clear()
    monkeypatch.setattr(
        fake.FakeProvider, "chat", lambda *_, **__: pytest.fail("No node may be asked.")
    )
    node.set_controls(sample_ai_on=True)
    own = node.add("NAS drive rail", colours=("Black",), collections=("Storage",))

    with unit_of_work(node.factory) as session, library.recorded_as_demo(utc_now()):
        sample = library.create_model(
            session, OWNER, NewModel("NAS drive rail", collections=("Storage",))
        ).model_id

    assert node.page()["never_looked_at"] == 1
    started = node.ask(own, sample, rules=True)
    assert started["run"]["total"] == 1

    found = {
        one["model_id"]: [(tag["tag"], tag["sample"]) for tag in one["suggestions"]]
        for one in node.page()["items"]
    }
    assert found == {str(own): [("PETG", False)], str(sample): [("bracket", True)]}
