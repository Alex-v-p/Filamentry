"""Running a trial with his model: stopping, going on, cancelling and what it never does."""

import logging
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from filamentry.ai import detection_settings, jobs_trials, trial_pictures, trial_runs, turns
from filamentry.ai.contracts import AiState
from filamentry.ai.models import TrialRun, TrialScore
from filamentry.ai.providers.base import ChatRequest, InvalidReply, TimedOut, Unreachable
from filamentry.ai.service import controls, store_health
from filamentry.core.clock import utc_now
from filamentry.core.database import Base, unit_of_work
from filamentry.core.idempotency import IdempotencyRecord
from filamentry.core.jobs import Job, JobStatus, Lane
from filamentry.core.settings import get_settings
from tests.test_activity_history_support import ask
from tests.test_ai_fakes import run_jobs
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
    run,
    upload,
)

pytestmark = pytest.mark.postgres

# Three failures of two pictures, and enough good ones.
LETTERS = "FSSFCCFSS" + "F" * 41


@pytest.fixture
def model(session_factory: Factory, monkeypatch: pytest.MonkeyPatch) -> OwnersModel:
    owners = OwnersModel(monkeypatch)
    owners.looks_at(LETTERS)

    return owners


def _post(client: TestClient, trial_id: str, action: str) -> Any:
    return client.post(f"{TRIAL}/{trial_id}/run{action}")


def _figures(view: dict[str, Any], sensitivity: str = "normal") -> dict[str, Any]:
    found: dict[str, Any] = next(
        one for one in view["result"]["figures"] if one["sensitivity"] == sensitivity
    )

    return found


def _history(client: TestClient) -> list[str]:
    entries = ask(client)["items"]

    return [one["summary"] for one in reversed(entries) if "trial" in one["summary"]]


# ── The normal way ──────────────────────────────────────────────────────────────────────────────
def test_a_finished_run_shows_what_the_model_found(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    trial_id = own_trial(client, LETTERS)
    assert page(client)["new"]["run_blocked_by"] is None
    shown = run(client, session_factory, trial_id)

    assert sorted(model.seen) == list(range(50))
    view = shown["with_result"]
    assert (view["id"], view["state"], shown["new"]) == (trial_id, "result", None)
    assert (view["kind"], view["is_example"]) == ("own", False)
    assert view["result"]["run"]["model_version"] == "vision-1"
    figures = _figures(view)
    assert (figures["failures_found"], figures["failures"], figures["false_alarms"]) == (3, 3, 0)
    assert (view["result"]["checked"], view["result"]["not_checked"]) == (50, 0)
    assert view["usual_gap_s"] == 30


def test_the_same_key_never_starts_two_runs(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    trial_id = own_trial(client, LETTERS)
    headers = {"Idempotency-Key": str(uuid4())}
    first, again = (client.post(f"{TRIAL}/{trial_id}/run", headers=headers) for _ in range(2))
    other = _post(client, trial_id, "")

    assert first.json() == again.json()
    assert (other.status_code, other.json()["code"]) == (409, "trial_runs")

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(TrialRun)) == 1


@pytest.mark.parametrize(
    ("letters", "reason"),
    [("SSFSSFCC" + "F" * 41, "too_few_labels"), ("SSFSF" + "F" * 46, "too_few_failures")],
)
def test_a_run_needs_50_labels_and_3_failures(
    client: TestClient, model: OwnersModel, letters: str, reason: str
) -> None:
    trial_id = own_trial(client, letters)

    assert page(client)["new"]["run_blocked_by"] == reason
    assert _post(client, trial_id, "").json()["code"] == reason
    assert model.requests == []


def test_a_picture_with_a_problem_on_its_own_is_no_failure(
    client: TestClient, model: OwnersModel
) -> None:
    """Criterion 38."""
    own_trial(client, "FSF")
    counts = page(client)["new"]["counts"]

    assert (counts["failures"], counts["single_problem_pictures"]) == (0, 1)


@pytest.mark.parametrize(
    ("state", "reason"), [("off", "ai_off"), ("away", "no_answer"), ("refused", "not_set_up")]
)
def test_without_ai_a_trial_is_prepared_but_does_not_run(
    client: TestClient, session_factory: Factory, model: OwnersModel, state: str, reason: str
) -> None:
    with unit_of_work(session_factory) as session:
        if state == "off":
            controls(session).enabled = False
        else:
            store_health(session, AiState.UNREACHABLE if state == "away" else AiState.REFUSED, None)

    trial_id = own_trial(client, LETTERS)

    assert page(client)["new"]["run_blocked_by"] == reason
    assert _post(client, trial_id, "").json()["code"] == reason
    assert model.requests == []


# ── No answer ───────────────────────────────────────────────────────────────────────────────────
def test_pictures_without_an_answer_are_not_checked_and_never_fine(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    """T15.5. Two in a row don't stop it, and an unusable answer is one."""

    def reply(request: ChatRequest) -> str:
        place = len(model.seen)
        answered = model._by_number(request)

        if place in (1, 2, 10):
            raise TimedOut("Late.")

        if place in (4, 5, 6, 7):
            raise InvalidReply("Not JSON.")

        return answered

    model.reply = reply
    view = run(client, session_factory, own_trial(client, LETTERS))["with_result"]

    assert (view["result"]["checked"], view["result"]["not_checked"]) == (43, 7)
    assert view["result"]["not_checked_reasons"] == [
        {"reason": "invalid_reply", "count": 4},
        {"reason": "model_timeout", "count": 3},
    ]
    assert _figures(view)["fine_s"] == 42 * 30


@pytest.mark.parametrize("failure", [TimedOut("Late."), Unreachable("Away.")])
def test_three_in_a_row_stop_it_and_it_goes_on_with_what_is_left(
    client: TestClient, session_factory: Factory, model: OwnersModel, failure: Exception
) -> None:
    def reply(request: ChatRequest) -> str:
        if len(model.seen) >= 20:
            raise failure

        return model._by_number(request)

    model.reply = reply
    trial_id = own_trial(client, LETTERS)
    view = run(client, session_factory, trial_id)["new"]

    assert (view["state"], view["result"]) == ("stopped", None)
    assert (view["current_run"]["done"], view["current_run"]["total"]) == (20, 50)
    assert len(model.requests) == 23

    with unit_of_work(session_factory) as session:
        store_health(session, AiState.READY, None)

    model.reply = model._by_number
    assert _post(client, trial_id, "/continue").json()["state"] == "running"
    run_jobs(session_factory, Lane.BACKGROUND)

    assert page(client)["with_result"]["result"]["checked"] == 50
    # Nothing was asked twice.
    assert sorted(model.seen) == list(range(50))


def test_another_model_in_between_starts_from_the_beginning(
    client: TestClient,
    session_factory: Factory,
    model: OwnersModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reply(request: ChatRequest) -> str:
        if len(model.seen) >= 20:
            raise TimedOut("Late.")

        return model._by_number(request)

    model.reply = reply
    trial_id = own_trial(client, LETTERS)
    run(client, session_factory, trial_id)
    monkeypatch.setenv("FILAMENTRY_AI_VISION_MODEL", "vision-2")
    get_settings.cache_clear()
    model.seen.clear()
    model.reply = model._by_number
    went_on = _post(client, trial_id, "/continue").json()

    assert (went_on["done"], went_on["model_version"]) == (0, "vision-2")
    run_jobs(session_factory, Lane.BACKGROUND)
    assert sorted(model.seen) == list(range(50))


def test_turning_ai_off_stops_it_before_the_next_picture(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    def reply(request: ChatRequest) -> str:
        if len(model.seen) == 9:
            with unit_of_work(session_factory) as session:
                controls(session).enabled = False

        return model._by_number(request)

    model.reply = reply
    view = run(client, session_factory, own_trial(client, LETTERS))["new"]

    assert (view["state"], view["current_run"]["stop_reason"]) == ("stopped", "ai_off")
    assert (view["current_run"]["done"], len(model.requests)) == (10, 10)


# ── Not one picture checked ─────────────────────────────────────────────────────────────────────
def _finished_trial_id(factory: Factory) -> str | None:
    """The trial that lets detection be turned on for an own printer."""
    with unit_of_work(factory) as session:
        found = detection_settings.finished_trial(session)

        return None if found is None else str(found.trial_id)


def _unusable(request: ChatRequest) -> str:
    raise InvalidReply("Not JSON.")


def test_a_first_run_without_one_usable_answer_is_no_result(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    model.reply = _unusable
    trial_id = own_trial(client, LETTERS)
    shown = run(client, session_factory, trial_id)
    view = shown["new"]

    assert (shown["with_result"], view["state"], view["result"]) == (None, "stopped", None)
    assert view["current_run"]["stop_reason"] == "invalid_reply"
    assert (view["current_run"]["done"], view["current_run"]["total"]) == (0, 50)
    assert _finished_trial_id(session_factory) is None
    assert _history(client)[-1] == (
        "Couldn't finish the trial\nThe model gave no usable answer, at 0 of 50 pictures."
    )

    # Every picture gets another chance.
    model.reply = model._by_number
    assert _post(client, trial_id, "/continue").json()["state"] == "running"
    run_jobs(session_factory, Lane.BACKGROUND)
    assert page(client)["with_result"]["result"]["checked"] == 50
    assert _finished_trial_id(session_factory) == trial_id


def test_a_new_trial_without_one_usable_answer_keeps_the_old_one(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    old_id = own_trial(client, LETTERS)
    before = run(client, session_factory, old_id)["with_result"]
    old_files = files()
    new_id = new_trial(client)

    for number, letter in enumerate(LETTERS):
        added = upload(client, new_id, image(number, at(number + 1000)))
        label(client, new_id, [added["picture_id"]], letter)

    model.reply = _unusable
    shown = run(client, session_factory, new_id)

    assert (shown["new"]["id"], shown["new"]["state"]) == (new_id, "stopped")
    assert shown["with_result"]["id"] == old_id
    assert shown["with_result"]["counts"] == before["counts"]
    assert shown["with_result"]["result"] == before["result"]
    assert set(old_files) <= set(files())
    assert _finished_trial_id(session_factory) == old_id


def test_a_run_again_without_its_files_keeps_the_earlier_scores(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    trial_id = own_trial(client, LETTERS)
    before = run(client, session_factory, trial_id)["with_result"]

    for name in files():
        (get_settings().pictures_dir / name).unlink()

    model.requests.clear()
    after = run(client, session_factory, trial_id)["with_result"]

    assert model.requests == []
    assert (after["state"], after["current_run"]["stop_reason"]) == ("stopped", "no_frame")
    assert after["result"] == before["result"]
    assert _history(client)[-1] == (
        "Couldn't finish the trial\nThere were no pictures to look at, at 0 of 50 pictures."
    )


def test_a_first_run_without_its_files_is_no_result(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    trial_id = own_trial(client, LETTERS)

    for name in files():
        (get_settings().pictures_dir / name).unlink()

    shown = run(client, session_factory, trial_id)

    assert (shown["with_result"], shown["new"]["state"]) == (None, "stopped")
    assert _finished_trial_id(session_factory) is None


def test_a_run_whose_pictures_were_all_skipped_meanwhile_is_no_result(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    trial_id = own_trial(client, LETTERS)
    assert _post(client, trial_id, "").status_code == 200
    assert label(client, trial_id, ids(client, trial_id), "-").status_code == 200
    run_jobs(session_factory, Lane.BACKGROUND)
    shown = page(client)

    assert (shown["with_result"], shown["new"]["state"]) == (None, "stopped")
    assert shown["new"]["current_run"]["stop_reason"] == "no_frame"
    assert _finished_trial_id(session_factory) is None


# ── Meanwhile ───────────────────────────────────────────────────────────────────────────────────
def test_while_it_runs_labels_change_and_nothing_else_does(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    trial_id = own_trial(client, LETTERS)
    [first, second, *_] = ids(client, trial_id)
    assert _post(client, trial_id, "").status_code == 200
    base, some = f"{TRIAL}/{trial_id}", {"picture_ids": [first]}
    answers = [
        client.post(f"{base}/pictures/leave-out", json=some),
        client.post(f"{base}/pictures/put-back", json=some),
        client.post(f"{base}/pictures/delete", json=some),
        client.post(f"{base}/pictures/remove-new"),
        client.post(f"{base}/pictures/from-alert", json={"alert_id": str(uuid4())}),
        client.post(f"{base}/pictures/from-saved-print", json={"saved_print_id": str(uuid4())}),
        client.post(
            f"/api/v1/ai/uploads/trials/{trial_id}/pictures", files={"file": ("a.png", image(99))}
        ),
        client.post(TRIAL, json={"kind": "sample"}),
        client.delete(base),
    ]

    assert {(one.status_code, one.json()["code"]) for one in answers} == {(409, "trial_runs")}
    assert page(client)["new"]["change_blocked_by"] == "trial_runs"
    assert label(client, trial_id, [second], "F").status_code == 200
    # Skipped before it was its turn: it isn't sent any more.
    assert label(client, trial_id, [first], "-").status_code == 200

    run_jobs(session_factory, Lane.BACKGROUND)
    assert 0 not in model.seen
    assert page(client)["with_result"]["counts"]["skipped"] == 1


def test_cancelling_throws_the_run_away_and_keeps_pictures_labels_and_the_old_result(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    trial_id = own_trial(client, LETTERS)
    before = run(client, session_factory, trial_id)["with_result"]

    def reply(request: ChatRequest) -> str:
        if len(model.seen) == 60:
            assert _post(client, trial_id, "/cancel").json()["state"] == "cancelled"

        return model._by_number(request)

    model.reply = reply
    after = run(client, session_factory, trial_id)["with_result"]

    assert (after["state"], after["result"]["run"]) == ("result", before["result"]["run"])
    assert (after["counts"], after["result"]["checked"]) == (before["counts"], 50)
    assert len(model.seen) == 61

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(TrialScore)) == 50


def test_a_run_again_replaces_the_result_only_when_it_is_ready(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    trial_id = own_trial(client, LETTERS)
    run(client, session_factory, trial_id)
    model.sees = lambda number: {}
    assert _post(client, trial_id, "").status_code == 200
    during = page(client)["with_result"]

    assert (during["state"], _figures(during)["failures_found"]) == ("running", 3)
    # Five pictures and more give a usual speed.
    assert during["current_run"]["left_s"] is not None

    run_jobs(session_factory, Lane.BACKGROUND)
    after = page(client)["with_result"]
    assert (after["state"], _figures(after)["failures_found"]) == ("result", 0)


def test_the_old_trial_and_its_pictures_stay_until_the_new_one_has_a_result(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    old_id = own_trial(client, LETTERS)
    run(client, session_factory, old_id)
    new_id = new_trial(client)
    assert new_id != old_id

    for number, letter in enumerate(LETTERS):
        added = upload(client, new_id, image(number, at(number + 1000)))
        label(client, new_id, [added["picture_id"]], letter)

    shown = page(client)
    assert (shown["with_result"]["id"], shown["new"]["id"]) == (old_id, new_id)

    shown = run(client, session_factory, new_id)
    assert (shown["with_result"]["id"], shown["new"]) == (new_id, None)
    assert client.get(f"{TRIAL}/{old_id}/pictures").status_code == 404


# ── The queue and the worker ────────────────────────────────────────────────────────────────────
def test_it_takes_one_turn_per_picture_so_a_question_goes_first(
    client: TestClient,
    session_factory: Factory,
    model: OwnersModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """I10: between two pictures the turn is free, and during one it isn't."""
    monkeypatch.setattr(turns, "POLL_INTERVAL_S", 0.01)
    held: list[bool] = []

    def reply(request: ChatRequest) -> str:
        if len(held) < 3:
            until = utc_now() + timedelta(seconds=0.05)

            try:
                with turns.turn(turns.Queue.QUESTIONS, until=until):
                    held.append(False)
            except turns.NoTurnError:
                held.append(True)

        return model._by_number(request)

    model.reply = reply
    run(client, session_factory, own_trial(client, LETTERS))

    assert held == [True, True, True]

    with turns.turn(turns.Queue.QUESTIONS, until=utc_now() + timedelta(seconds=1)):
        pass


def test_after_each_round_other_background_work_goes_first(
    client: TestClient,
    session_factory: Factory,
    model: OwnersModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Also three pictures without an answer in a row are counted over the rounds."""
    monkeypatch.setattr(trial_runs, "ROUND_S", 0)
    trial_id = own_trial(client, LETTERS)
    assert run(client, session_factory, trial_id)["with_result"]["result"]["checked"] == 50

    def reply(request: ChatRequest) -> str:
        raise TimedOut("Late.")

    model.reply = reply
    view = run(client, session_factory, trial_id)["with_result"]
    assert (view["state"], view["current_run"]["done"]) == ("stopped", 0)


def test_a_run_whose_job_died_can_go_on(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    trial_id = own_trial(client, LETTERS)
    _post(client, trial_id, "")

    with unit_of_work(session_factory) as session:
        job = session.scalars(select(Job).where(Job.kind == trial_runs.JOB_KIND)).one()
        job.status = JobStatus.FAILED

    jobs_trials.clean_up(session_factory)
    assert page(client)["new"]["state"] == "stopped"
    assert _post(client, trial_id, "/continue").status_code == 200
    run_jobs(session_factory, Lane.BACKGROUND)
    assert page(client)["with_result"]["result"]["checked"] == 50


# ── What it never does ──────────────────────────────────────────────────────────────────────────
_ITS_OWN = ("ai_", "activity_", "jobs", "idempotency_", "unsaved_requests")


def _rows_elsewhere(factory: Factory) -> dict[str, int]:
    with factory() as session:
        return {
            table.name: session.scalar(select(func.count()).select_from(table)) or 0
            for table in Base.metadata.sorted_tables
            if not table.name.startswith(_ITS_OWN)
        }


def test_a_trial_touches_no_alert_print_spool_reservation_or_plan(
    client: TestClient,
    session_factory: Factory,
    model: OwnersModel,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A45 and A29."""
    caplog.set_level(logging.DEBUG)
    trial_id = new_trial(client)

    for number, letter in enumerate(LETTERS):
        added = upload(client, trial_id, image(number, at(number)), f"secret-{number}.png")
        label(client, trial_id, [added["picture_id"]], letter)

    page(client)
    before = _rows_elsewhere(session_factory)
    model.sees = lambda number: {"loose_strands": 0.99}
    run(client, session_factory, trial_id)

    assert _rows_elsewhere(session_factory) == before
    assert "secret-" not in caplog.text

    with session_factory() as session:
        stored = [str(one.result) for one in session.scalars(select(IdempotencyRecord))]

    assert not any("secret-" in one for one in stored)
    assert "secret-" not in str(ask(client))


def test_the_history_has_one_line_for_what_the_owner_did(
    client: TestClient, session_factory: Factory, model: OwnersModel
) -> None:
    """I19: also for files that came in one request each."""
    trial_id = new_trial(client)
    upload_id = str(uuid4())

    for number, letter in enumerate(LETTERS):
        added = upload(client, trial_id, image(number, at(number)), upload_id=upload_id)
        label(client, trial_id, [added["picture_id"]], letter)

    trial_pictures.record_uploads(session_factory)
    assert _history(client) == []

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(trial_pictures, "UPLOAD_QUIET_AFTER", timedelta(0))

        for _ in range(2):
            trial_pictures.record_uploads(session_factory)

    _post(client, trial_id, "")
    _post(client, trial_id, "/cancel")
    run(client, session_factory, trial_id)
    assert client.delete(f"{TRIAL}/{trial_id}").json()["with_result"] is None

    assert _history(client) == [
        "Added 50 pictures to the trial",
        "Started a trial with 50 pictures",
        "Cancelled the trial",
        "Started a trial with 50 pictures",
        "Finished the trial\nMedium found 3 of 3 failures. 0 false alarms in 22 min.",
        "Deleted a trial",
    ]
