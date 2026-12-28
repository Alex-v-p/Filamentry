"""The owner's questions: what is asked, what the app fills in, and what is never shown."""

import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from filamentry.ai import tools
from filamentry.ai.models import Run
from filamentry.ai.providers.base import ChatRequest, InvalidReply, TimedOut, Unreachable
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from tests.test_ai_ask_support import API, Demo, Factory, Node, load, plain, text_of
from tests.test_ai_fakes import run_jobs

pytestmark = pytest.mark.postgres

VERSIONS = "Which version fit, and what did I change?"


@pytest.fixture
def node(monkeypatch: pytest.MonkeyPatch, session_factory: Factory) -> Node:
    return Node(monkeypatch)


@pytest.fixture
def demo(
    session_factory: Factory, client: TestClient, monkeypatch: pytest.MonkeyPatch, node: Node
) -> Demo:
    return load(session_factory, client, monkeypatch)


def _sleeve(demo: Demo) -> dict[str, Any]:
    return {"subject": {"kind": "model", "id": str(demo.model("Split Ethernet sleeve"))}}


# ── Which version fit (D8, criteria 1 and 28) ───────────────────────────────────────────────────
def test_an_answer_has_the_values_of_the_app_in_the_words_of_the_model(
    demo: Demo, node: Node
) -> None:
    node.chooses("compare_versions")
    node.texts = [
        {
            "title": "{revision_2} fit",
            "sentences": [
                "You made the collar shorter: the part went from {high_before_1} to "
                "{high_after_1} high."
            ],
        }
    ]
    asked = demo.ask(VERSIONS, **_sleeve(demo))
    answer = asked["answer"]

    assert asked["outcome"] == "answer"
    assert plain(answer["title"]) == "Revision b fit"
    assert "from 18 mm to 12 mm high" in plain(answer["sentences"][0])
    assert answer["text_by"] == "ai"
    assert (asked["subject"]["name"], asked["subject_from"]) == ("Split Ethernet sleeve", "open")
    assert [plain(one) for one in answer["not_known"]] == [
        "Which filament Revision a used, and how much",
        "Whether the slicer settings changed too",
    ]
    sources = {one["kind"]: plain(one["line"]) for one in answer["sources"]}
    assert "2026-01-12" in sources["print"] and "12.7 g" in sources["print"]
    assert answer["main_link"]["name"] == "Revision b"

    # The names of the places and what stands in them; the question itself is only data.
    assert "{high_after_1}" in node.requests[1].data["places"]


@pytest.mark.parametrize(
    "sentence",
    [
        "You printed it three times.",
        "It is 12 mm high.",
        "It fits like the Headphone hook.",
        "It is {depth_of_nothing} high.",
        "Het deel is korter gemaakt en past nu wel in de muur.",
    ],
)
def test_a_text_with_a_value_of_its_own_is_never_shown(
    demo: Demo, node: Node, sentence: str
) -> None:
    node.chooses("compare_versions")
    node.texts = [{"title": "{revision_2} fit", "sentences": [sentence]}] * 2
    asked = demo.ask(VERSIONS, **_sleeve(demo))

    assert (asked["outcome"], asked["answer"]) == ("unusable_reply", None)
    # One repair, that says why by a code and doesn't repeat the text.
    assert len(node.requests) == 3
    assert sentence not in (node.requests[2].repair_note or "")
    assert sentence not in demo.client.get(f"/api/v1/ai/runs/{asked['run_id']}").text


def test_the_second_text_counts_when_the_first_cannot_be_used(demo: Demo, node: Node) -> None:
    node.chooses("compare_versions")
    node.texts = [
        {"title": "Revision 2 fit", "sentences": ["It fits."]},
        {"title": "{revision_2} fit", "sentences": ["The part is not as high as it was."]},
    ]

    assert plain(demo.ask(VERSIONS, **_sleeve(demo))["answer"]["title"]) == "Revision b fit"


def test_without_a_model_the_one_opened_last_is_taken(demo: Demo, node: Node) -> None:
    node.chooses("is_there_enough")

    assert demo.ask("Is there enough filament?")["subject_from"] == "last_opened"


def test_a_name_that_several_models_have_is_asked_back(demo: Demo, node: Node) -> None:
    node.chooses("compare_versions", model_text="two-piece sample")
    asked = demo.ask("Which version of the two-piece sample fit?")

    assert asked["outcome"] == "which_one"
    assert [one["name"] for one in asked["candidates"]] == ["Two-piece sample"] * 2


def test_a_model_that_is_not_there_gives_no_answer_about_another(demo: Demo, node: Node) -> None:
    node.chooses("compare_versions", model_text="zeppelin")
    asked = demo.ask("Which version of the zeppelin fit?")

    assert (asked["outcome"], asked["answer"]) == ("no_source", None)


# ── Filters (criterion 2) ───────────────────────────────────────────────────────────────────────
def test_a_question_becomes_filters_in_its_own_order(demo: Demo, node: Node) -> None:
    node.chooses(
        "find_plates",
        max_grams="50",
        material="petg",
        colour_name="black",
        unused_words=["quickly", "invented"],
    )
    asked = demo.ask("small parts under 50 g of black PETG quickly")
    found = asked["filters"]

    assert asked["outcome"] == "filters"
    assert [one["name"] for one in found["filters"]] == ["maxg", "colour", "material"]
    assert found["filters"][0]["values"] == ["50"]
    assert [(one["word"], one["filter"]["name"]) for one in found["taken_for"]] == [
        ("small", "maxg")
    ]
    assert found["unused_words"] == ["quickly"]

    address = {
        "max_grams": "50",
        "colours": found["filters"][1]["values"],
        "materials": found["filters"][2]["values"],
    }
    rows = demo.client.get("/api/v1/catalogue/grams", params=address).json()
    assert len(rows["matches"]) == 4
    assert [row["model"]["name"] for row in rows["no_estimate"]] == ["Filament shelf label"]


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Find PETG parts under 50 g", ["50"]),
        ("Find PETG parts under 12,25 g", ["12.25"]),
        ("Find PETG parts under 50 g or 80 g", []),
        ("Find PETG parts under 12.255 g", []),
        ("Find PETG parts", []),
    ],
)
def test_a_model_cannot_set_the_gram_limit(
    demo: Demo, node: Node, question: str, expected: list[str]
) -> None:
    node.chooses("find_plates", max_grams="500", material="PETG")
    found = demo.ask(question)["filters"]["filters"]

    assert [value for row in found if row["name"] == "maxg" for value in row["values"]] == expected
    assert any(row["name"] == "material" for row in found)


def test_a_word_that_is_no_choice_is_named_and_never_guessed(demo: Demo, node: Node) -> None:
    node.chooses("find_plates", max_grams="50", material="unobtainium")
    found = demo.ask("parts under 50 g of unobtainium")["filters"]

    assert [one["name"] for one in found["filters"]] == ["maxg"]
    assert found["unused_words"] == ["unobtainium"]


# ── Printer commands (criterion 4) ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "command",
    ["Pause the print", "please stop it", "Can you heat the bed?", "Send this to the printer"],
)
def test_a_printer_command_is_refused_before_anything_is_sent(
    demo: Demo, node: Node, command: str
) -> None:
    asked = demo.ask(command)

    assert (asked["outcome"], asked["refused_printer_command"]) == ("printer_command", True)
    assert node.requests == []


def test_a_command_that_the_model_reads_is_refused_too(demo: Demo, node: Node) -> None:
    node.chooses("printer_command")

    assert demo.ask("The nozzle should be hotter")["outcome"] == "printer_command"


@pytest.mark.parametrize(
    "question",
    [
        "Is something wrong with this print?",
        "Why did the print stop?",
        "What did I print since December?",
        "Which model did I start with?",
        "How do I pause the print?",
    ],
)
def test_a_question_about_a_print_is_no_command(question: str) -> None:
    assert not tools.without_printer_commands(question).has_command


def test_there_is_no_kind_of_question_that_acts() -> None:
    assert set(tools.DESCRIPTIONS) == set(tools.Intent)
    assert set(tools.Intent) == {
        "search_library",
        "find_plates",
        "compare_versions",
        "explain_spool_fit",
        "is_there_enough",
        "print_status",
        "suggest_tags",
        "change_library",
        "printer_command",
        "not_about_the_app",
    }


# ── What goes wrong ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("failure", "outcome"),
    [
        (TimedOut("slow"), "too_late"),
        (InvalidReply("bad"), "unusable_reply"),
        (Unreachable("asleep"), "no_answer"),
    ],
)
def test_a_failure_has_its_own_result_and_can_be_tried_again(
    demo: Demo, node: Node, failure: Any, outcome: str
) -> None:
    node.choice = failure
    failed = demo.ask("What is this?")
    assert failed["outcome"] == outcome

    node.chooses("not_about_the_app")
    again = demo.client.post(f"{API}/runs/{failed['run_id']}/retry").json()
    run_jobs(demo.factory, Lane.ASK)

    assert demo.read(again["id"])["outcome"] == "not_about_the_app"
    assert demo.read(failed["run_id"])["outcome"] == outcome


def test_a_reply_after_cancelling_is_thrown_away(demo: Demo, node: Node) -> None:
    def cancelled_meanwhile(_: ChatRequest) -> dict[str, Any]:
        run_id = demo.client.get(f"{API}/runs").json()["items"][0]["id"]
        demo.client.post(f"{API}/questions/{run_id}/cancel")

        return {"intent": "not_about_the_app"}

    node.choice = cancelled_meanwhile
    asked = demo.ask("What is this?")

    assert (asked["status"], asked["outcome"]) == ("cancelled", "cancelled")


def test_a_new_question_of_the_same_tab_cancels_the_one_it_replaces(demo: Demo, node: Node) -> None:
    first = demo.client.post(f"{API}/questions", json={"question": "First"}).json()
    waiting = demo.client.post(f"{API}/questions", json={"question": "Other tab"}).json()
    assert (waiting["questions_before"], waiting["longest_wait_s"]) == (1, 120)

    second = demo.ask("Second", replaces_run_id=first["run_id"])

    assert demo.read(first["run_id"])["status"] == "cancelled"
    assert second["status"] == "succeeded"
    assert demo.read(waiting["run_id"])["status"] == "succeeded"


def test_with_ai_off_nothing_is_asked_and_an_old_answer_stays(demo: Demo, node: Node) -> None:
    asked = demo.ask("What is the weather?")
    sent = len(node.requests)
    page = demo.client.get(f"{API}/settings").json()
    demo.client.put(f"{API}/settings", json={**page, "ai_on": False})
    refused = demo.client.post(f"{API}/questions", json={"question": "And now?"})

    assert (refused.status_code, refused.json()["code"]) == (503, "ai_switched_off")
    assert demo.read(asked["run_id"])["outcome"] == "not_about_the_app"
    assert len(node.requests) == sent


# ── Private ─────────────────────────────────────────────────────────────────────────────────────
def test_the_words_of_a_question_are_only_in_its_run(
    demo: Demo, node: Node, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    marker = "Zanzibarquestion"
    node.choice = InvalidReply("bad")
    key = {"Idempotency-Key": "asked-with-this-key"}
    body = {"question": f"Where is my {marker}?"}
    asked = demo.client.post(f"{API}/questions", json=body, headers=key).json()
    run_jobs(demo.factory, Lane.ASK)

    # The same request again is the same question; another text with that key is a mistake.
    again = demo.client.post(f"{API}/questions", json=body, headers=key).json()
    other = demo.client.post(f"{API}/questions", json={"question": "Other"}, headers=key)
    assert again["run_id"] == asked["run_id"]
    assert (other.status_code, other.json()["code"]) == (409, "idempotency_key_reused")

    with unit_of_work(demo.factory) as session:
        tables = session.scalars(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        ).all()
        holding = [
            table
            for table in tables
            if session.scalar(
                text(f'SELECT count(*) FROM "{table}" AS r WHERE r::text ILIKE :marker'),  # noqa: S608
                {"marker": f"%{marker}%"},
            )
        ]

    assert holding == ["ai_runs"]
    assert marker not in caplog.text


def test_after_30_days_only_that_it_was_asked_is_left(demo: Demo, node: Node) -> None:
    asked = demo.ask("What is the weather?")

    with unit_of_work(demo.factory) as session:
        run = session.scalars(select(Run)).one()
        run.request, run.result, run.kept_until = {"model_id": None}, None, None

    kept = demo.read(asked["run_id"])
    assert (kept["outcome"], kept["question"]) == ("no_longer_kept", None)


def test_a_filament_answer_never_waits_for_the_model_to_write(demo: Demo, node: Node) -> None:
    node.chooses("explain_spool_fit")
    enclosure = {"subject": {"kind": "model", "id": str(demo.model("NAS enclosure"))}}
    answer = demo.ask("Why can't I fit this job?", **enclosure)["answer"]

    assert answer["text_by"] == "app" and len(node.requests) == 1
    assert "at least 16 g short" in text_of(answer)
