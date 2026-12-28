"""Labels, leaving out and deleting, and what each row of the mistakes stands for."""

from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.ai import detection_settings, jobs_trials, trial_page, trial_pictures
from filamentry.ai.contracts import AiState, DetectionSource, Sensitivity
from filamentry.ai.providers.base import ChatRequest, TimedOut
from filamentry.core.database import unit_of_work
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind
from tests.demo_loaded import demo_counts_as_loaded
from tests.test_ai_detection_support import turn_on
from tests.test_ai_trial_support import (
    TRIAL,
    Factory,
    OwnersModel,
    at,
    files,
    ids,
    image,
    label,
    new_trial,
    own_trial,
    page,
    rows,
    run,
    sample_file,
    upload,
)

pytestmark = pytest.mark.postgres


@pytest.fixture
def model(session_factory: Factory, monkeypatch: pytest.MonkeyPatch) -> OwnersModel:
    return OwnersModel(monkeypatch)


@pytest.fixture
def example(session_factory: Factory) -> str:
    with unit_of_work(session_factory) as session:
        trial_page.load_example(session)
        trial = trial_page.trial_state.with_result(session)
        assert trial is not None

        return str(trial.id)


def _act(client: TestClient, trial_id: str, action: str, picture_ids: list[str]) -> Any:
    return client.post(
        f"{TRIAL}/{trial_id}/pictures/{action}", json={"picture_ids": picture_ids}
    ).json()


def _mistakes(
    client: TestClient, trial_id: str, sensitivity: str = "normal", **query: Any
) -> dict[str, Any]:
    answer = client.get(
        f"{TRIAL}/{trial_id}/mistakes", params={"sensitivity": sensitivity, **query}
    )
    assert answer.status_code == 200, answer.text
    found: dict[str, Any] = answer.json()

    return found


def _figures(view: dict[str, Any], sensitivity: str = "normal") -> dict[str, Any]:
    found: dict[str, Any] = next(
        one for one in view["result"]["figures"] if one["sensitivity"] == sensitivity
    )

    return found


# ── Labels and groups ───────────────────────────────────────────────────────────────────────────
def test_every_group_is_counted_apart_and_a_label_puts_one_back(client: TestClient) -> None:
    trial_id = own_trial(client, "SS--..FFF")
    in_order = ids(client, trial_id)
    left_out = _act(client, trial_id, "leave-out", [in_order[8], in_order[2]])
    counts = page(client)["new"]["counts"]

    assert left_out["changed"] == 2
    assert {name: counts[name] for name in ("labelled", "not_labelled", "skipped", "left_out")} == {
        "labelled": 4,
        "not_labelled": 2,
        "skipped": 1,
        "left_out": 2,
    }
    shown = {
        view: len(rows(client, trial_id, show=view))
        for view in ("all", "not_labelled", "skipped", "left_out")
    }
    assert shown == {"all": 9, "not_labelled": 2, "skipped": 1, "left_out": 2}

    assert _act(client, trial_id, "put-back", [in_order[8]])["changed"] == 1
    assert _act(client, trial_id, "put-back", [in_order[8]])["changed"] == 0
    assert label(client, trial_id, [in_order[2]], "C").json()["changed"] == 1
    counts = page(client)["new"]["counts"]
    assert (counts["labelled"], counts["left_out"], counts["skipped"]) == (6, 0, 1)

    # No label again, and a label with "skipped" is nothing.
    assert label(client, trial_id, [in_order[2]], ".").json()["changed"] == 1
    both = {"picture_ids": in_order[:1], "label": "lifted_corner", "skipped": True}
    assert client.put(f"{TRIAL}/{trial_id}/labels", json=both).status_code == 422


def test_remove_all_can_be_undone_until_the_clean_up(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    trial_id = own_trial(client, "SSF")
    before = rows(client, trial_id)
    removed = client.post(f"{TRIAL}/{trial_id}/pictures/remove-new").json()
    jobs_trials.clean_up(session_factory)

    assert (removed["changed"], rows(client, trial_id), len(files())) == (3, [], 3)
    assert _act(client, trial_id, "put-back", removed["picture_ids"])["changed"] == 3
    assert rows(client, trial_id) == before

    client.post(f"{TRIAL}/{trial_id}/pictures/remove-new")
    # The same file again is a new picture without a label.
    assert upload(client, trial_id, image(0, at(0)))["outcome"] == "added"
    assert rows(client, trial_id)[0]["label"] is None
    monkeypatch.setattr(trial_pictures, "REMOVED_KEPT_FOR", timedelta(0))
    jobs_trials.clean_up(session_factory)
    assert (len(rows(client, trial_id)), len(files())) == (1, 1)


def test_remove_all_beside_a_result_takes_only_what_came_after_it(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    letters = "SSFCCFSS" + "F" * 42
    model.looks_at(letters)
    trial_id = own_trial(client, letters)
    run(client, session_factory, trial_id)
    upload(client, trial_id, image(200, at(200)))
    counts = page(client)["with_result"]["counts"]

    assert (counts["added_since_result"], counts["not_labelled"]) == (1, 1)
    assert client.post(f"{TRIAL}/{trial_id}/pictures/remove-new").json()["changed"] == 1
    assert len(rows(client, trial_id)) == 50


def test_choosing_the_sample_pictures_keeps_the_own_ones(client: TestClient) -> None:
    own_id = own_trial(client, "SSF")
    sample_id = new_trial(client, "sample")

    assert page(client)["new"]["id"] == sample_id
    assert new_trial(client) == own_id
    assert [row["label"] for row in rows(client, own_id)][:2] == ["loose_strands"] * 2
    assert client.get(f"{TRIAL}/{sample_id}/pictures").status_code == 404


# ── Mistakes ────────────────────────────────────────────────────────────────────────────────────
def test_a_false_alarm_names_only_its_own_two_pictures(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    """Criterion 23: 2 pictures inside many with the label "Nothing wrong"."""
    letters = "SSFCCFSS" + "F" * 72
    model.looks_at(letters[:40] + "CC" + letters[42:])
    trial_id = own_trial(client, letters)
    in_order = ids(client, trial_id)
    run(client, session_factory, trial_id)
    [row] = _mistakes(client, trial_id)["items"]

    assert (row["sort"], row["kind"], row["labels"]) == (
        "false_alarm",
        "lifted_corner",
        ["nothing_wrong"],
    )
    its_own = [one["id"] for one in row["pictures"]]
    assert its_own == in_order[40:42]
    assert [one["position"] for one in row["pictures"]] == [40, 41]
    assert row["explanation"] is None

    assert _act(client, trial_id, "delete", its_own) == {"changed": 2, "picture_ids": its_own}
    assert len(files()) == 78
    assert ids(client, trial_id) == in_order[:40] + in_order[42:]
    view = page(client)["with_result"]
    assert _figures(view)["false_alarms"] == 0
    assert _figures(view)["failures_found"] == 3


@pytest.mark.parametrize(
    ("seen", "said", "said_kind", "said_in", "not_checked"),
    [
        ("CSF?FFFF", "other_problem", "lifted_corner", 1, 1),
        ("FSFF??FF", "too_short", "loose_strands", 1, 2),
        ("????????", "nothing_checked", None, None, 8),
        ("FFF??FFF", "partly_checked", None, 6, 2),
        ("FFFFFFFF", "nothing_wrong", None, None, 0),
    ],
)
def test_what_detection_said_about_a_missed_failure(
    client: TestClient,
    session_factory: Factory,
    model: OwnersModel,
    seen: str,
    said: str,
    said_kind: str | None,
    said_in: int | None,
    not_checked: int,
) -> None:
    """C28.37 and criterion 35: "nothing wrong" only when all 8 were checked."""
    letters = "SSSSSSSS" + "FCCFCC" + "F" * 40
    given = seen + letters[8:]
    # Two of the eight at a time, so that the run goes on.
    order = {number: number for number in range(len(letters))}

    def reply(request: ChatRequest) -> str:
        answered = model._by_number(request)

        if given[order[model.seen[-1]]] == "?":
            raise TimedOut("Late.")

        return answered

    model.sees = lambda number: {
        "S": {"loose_strands": 0.9},
        "C": {"lifted_corner": 0.9},
    }.get(given[number], {})
    model.reply = reply

    with pytest.MonkeyPatch.context() as patch:
        # How many in a row stop a run is another test.
        patch.setattr(trial_page.trial_runs.detection_rules, "UNANSWERED_IN_A_ROW", 99)
        trial_id = own_trial(client, letters)
        run(client, session_factory, trial_id)

    [row] = _mistakes(client, trial_id, show="missed")["items"]
    assert (row["said"], row["said_kind"], row["said_in"]) == (said, said_kind, said_in)
    assert (len(row["pictures"]), row["not_checked"]) == (8, not_checked)
    assert row["not_checked_reason"] == ("model_timeout" if not_checked else None)


def test_labels_that_all_change_afterwards_leave_nothing_to_measure(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    """Criterion 18."""
    letters = "SSFCCFSS" + "F" * 112
    trial_id = own_trial(client, letters)
    run(client, session_factory, trial_id)
    assert label(client, trial_id, ids(client, trial_id), "F").status_code == 200
    view = page(client)["with_result"]
    figures = _figures(view)

    assert (figures["failures"], figures["failures_found"], figures["not_recognised"]) == (
        0,
        None,
        None,
    )
    assert (figures["false_alarms"], figures["fine_s"]) == (0, 3600)
    assert (view["state"], view["run_blocked_by"]) == ("result", "too_few_failures")


# ── The example ─────────────────────────────────────────────────────────────────────────────────
def test_the_example_over_http(client: TestClient, example: str) -> None:
    view = page(client)["with_result"]

    assert (view["id"], view["kind"], view["is_example"]) == (example, "sample", True)
    assert (view["result"]["run"]["model_version"], view["result"]["run"]["started_at"]) == (
        None,
        None,
    )
    assert [
        (one["sensitivity"], one["failures_found"], one["false_alarms"])
        for one in view["result"]["figures"]
    ] == [("low", 6, 0), ("normal", 9, 2), ("high", 11, 9)]
    assert (view["result"]["checked"], view["result"]["not_checked"]) == (612, 28)

    note = client.get("/api/v1/ai/detection/page").json()["trial"]
    assert note == {
        "kind": "sample",
        "is_example": True,
        "sensitivity": "normal",
        "failures_found": 9,
        "failures": 12,
        "false_alarms": 2,
        "fine_s": 16200,
    }


def test_the_five_mistakes_of_the_example_on_medium(client: TestClient, example: str) -> None:
    found = _mistakes(client, example)

    assert (found["total"], found["missed"], found["false_alarms"]) == (5, 3, 2)
    assert [(one["explanation"], len(one["pictures"]), one["said"]) for one in found["items"]] == [
        ("corner_rose_slowly", 8, "nothing_wrong"),
        ("corner_out_of_view", 5, "nothing_wrong"),
        ("behind_print_head", 4, "too_short"),
        ("window_light", 2, None),
        ("window_light", 2, None),
    ]
    second = _mistakes(client, example, "high", limit=4, offset=8)
    assert (second["total"], len(second["items"])) == (10, 2)


def test_how_long_it_must_last_counts_the_example_again(
    client: TestClient, session_factory: Factory, example: str
) -> None:
    with unit_of_work(session_factory) as session:
        detection_settings.settings(session).persistence_s = 120

    view = page(client)["with_result"]
    assert (view["result"]["persistence_s"], _figures(view)["false_alarms"]) == (120, 0)
    assert client.get("/api/v1/ai/detection/page").json()["trial"]["false_alarms"] == 0


def test_running_the_example_with_the_owners_model_sends_all_640_and_replaces_it(
    client: TestClient, session_factory: Factory, model: OwnersModel, example: str
) -> None:
    """Criterion 9: also when it finds none of the 12."""
    sent: list[bytes] = []

    def reply(request: ChatRequest) -> str:
        sent.append(request.pictures[0].data)

        return '{"loose_strands": 0.1, "lifted_corner": 0.1, "part_moved": 0.1}'

    model.reply = reply
    view = run(client, session_factory, example)["with_result"]

    assert (len(sent), len(set(sent)), sent[0]) == (640, 640, sample_file())
    assert (view["is_example"], view["result"]["run"]["model_version"]) == (False, "vision-1")
    assert [one["failures_found"] for one in view["result"]["figures"]] == [0, 0, 0]
    assert (view["result"]["checked"], view["result"]["not_checked"]) == (640, 0)

    with unit_of_work(session_factory) as session:
        # A real run over the sample pictures counts for an own printer.
        assert detection_settings.finished_trial(session) is not None


def test_the_sample_ai_gives_the_example_and_checks_nothing_of_the_owner(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    demo_counts_as_loaded(monkeypatch)

    with unit_of_work(session_factory) as session:
        trial_page.service.controls(session).sample_ai_on = True

    own_id = own_trial(client, "SSFCCFSS" + "F" * 42)
    assert page(client)["new"]["run_blocked_by"] == "sample_ai"
    assert client.post(f"{TRIAL}/{own_id}/run").json()["code"] == "sample_ai"

    shown = run(client, session_factory, new_trial(client, "sample"))
    view = shown["with_result"]
    assert (view["is_example"], view["result"]["run"]["model_version"]) == (True, None)
    assert _figures(view)["failures_found"] == 9
    # The own pictures wait.
    assert shown["new"]["id"] == own_id

    with unit_of_work(session_factory) as session:
        assert detection_settings.finished_trial(session) is None


# ── "Turn on with Medium" ───────────────────────────────────────────────────────────────────────
class _Followed:
    def __init__(self, kind: SourceKind) -> None:
        self.kind = kind
        self.printer_id = "one"


@pytest.mark.parametrize(
    ("kind", "is_on", "expected"),
    [
        (SourceKind.DEMO, False, [None, None, None]),
        (SourceKind.DEMO, True, [None, "in_use", None]),
        (SourceKind.OWN, False, ["example_only"] * 3),
    ],
)
def test_the_example_turns_detection_on_for_the_recording_only(
    client: TestClient,
    session_factory: Factory,
    model: OwnersModel,
    example: str,
    monkeypatch: pytest.MonkeyPatch,
    kind: SourceKind,
    is_on: bool,
    expected: list[str | None],
) -> None:
    monkeypatch.setattr(printer, "source_state", lambda session: _Followed(kind))
    monkeypatch.setattr(printer, "get_printer", lambda session, printer_id: None)
    monkeypatch.setattr(detection_settings.detection_print, "has_camera", lambda row: True)

    if is_on:
        turn_on(session_factory, DetectionSource.DEMO)
    else:
        _turn_off(session_factory, DetectionSource.DEMO)

    with session_factory() as session:
        blocks = [_block(session, one) for one in Sensitivity]
        # That the node sleeps is no reason.
        trial_page.service.store_health(session, AiState.UNREACHABLE, None)
        assert [_block(session, one) for one in Sensitivity] == blocks

    assert blocks == expected


def _block(session: Session, sensitivity: Sensitivity) -> str | None:
    return trial_page._turn_on_blocked_by(session, sensitivity)


def _turn_off(factory: Factory, source: DetectionSource) -> None:
    turn_on(factory, source)

    with unit_of_work(factory) as session:
        row = session.get(detection_settings.DetectionSwitch, source)
        assert row is not None
        row.is_on = False
