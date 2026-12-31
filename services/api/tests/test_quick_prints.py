"""Owner actions on synthetic prints. Workshop repeats each write with its original key."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from filamentry.planner.models import RunRow
from tests.filament_scene import at
from tests.pushed_ledger import store_pushed_ledger
from tests.test_printer_results_support import ATTEMPTS, Workshop, key, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]


def test_anonymous_open_log_and_undo(workshop: Workshop) -> None:
    saved = workshop.log("unknown", lines=[])
    assert saved["label"].startswith("Print · logged ")
    assert saved["model_id"] is saved["started_at"] is saved["ended_after"] is None
    assert saved["contents"] == []
    assert saved["owner_result"] == "unknown"
    assert saved["usage_lines"][0]["grams"] is None
    assert saved["undo"] == {"kind": "printer", "id": saved["undo_id"]}
    assert workshop.undo(saved["undo_id"]).is_success
    assert workshop.get(saved["id"])["removed_at"]


def test_model_only_start_and_manual_finish(workshop: Workshop) -> None:
    model = workshop.model("Clip")
    started = workshop.log(None, status="started", model_id=str(model), outside_plan=True)
    assert started["started_at"] and started["model_id"] == str(model)
    page = workshop.client.get(f"/api/v1/printer/prints/{started['id']}").json()
    form = workshop.client.get(f"{ATTEMPTS}/{started['id']}/form").json()
    assert page["basis"] == form["basis"]
    assert [line["estimate_g"] for line in page["attempt"]["suggested_lines"]] == [
        line["estimate_g"] for line in form["lines"]
    ]
    done = workshop.confirm(started["id"], "failed", patch=True, lines=[])
    assert done["ended_by"] and done["end_seen"] and done["planned_run_id"] is None
    assert done["outside_plan"] and done["usage_lines"][0]["grams"] is None
    assert workshop.good_pieces("Clip") == 0


def test_conflicting_subjects_never_move_stock(workshop: Workshop) -> None:
    model = workshop.model("Clip")
    workshop.model("Pin")
    plate = workshop.plate("Pin", "01", "24")
    before = workshop.everything()
    for fields in (
        {"outside_plan": True, "planned_run_id": str(uuid4())},
        {"model_id": str(model), "plate_id": str(plate)},
        {"status": "started"},
    ):
        response = workshop.client.post(ATTEMPTS, headers=key(), json={"result": "good", **fields})
        assert response.status_code == 422
        assert workshop.everything() == before


def test_partial_is_never_an_inferred_full_plate(workshop: Workshop) -> None:
    workshop.model("Clip")
    plate = workshop.plate("Clip", "01", "24", copies=4)
    printed = workshop.log("partly_good", plate_id=str(plate))
    assert printed["owner_result"] == "partly_good"
    assert workshop.good_pieces("Clip") == 0
    revised = workshop.confirm(printed["id"], "partly_good", patch=True)
    assert revised["owner_result"] == "partly_good"
    assert workshop.good_pieces("Clip") == 0
    revision = str(workshop.revisions["Clip"])
    workshop.confirm(
        printed["id"], "partly_good", patch=True, contents=[{"revision_id": revision, "good": 2}]
    )
    assert workshop.good_pieces("Clip") == 2
    refused = workshop.send(
        printed["id"], "confirm", patch=True, contents=[{"revision_id": revision, "good": 5}]
    )
    assert refused.status_code == 422
    assert workshop.good_pieces("Clip") == 2


def test_unknown_keeps_fit_and_untouched_usage(workshop: Workshop) -> None:
    workshop.model("Clip")
    revision = str(workshop.revisions["Clip"])
    saved = workshop.log(
        revision_id=revision,
        lines=[workshop.line("Black A", "12.345", after_weigh_in_g="12.345")],
        contents=[{"revision_id": revision, "good": 1, "failed": 0, "fit": "fit_confirmed"}],
    )
    changed = workshop.confirm(saved["id"], "unknown", patch=True)
    assert changed["usage_lines"] == saved["usage_lines"]
    assert workshop.net("Black A") == Decimal("170.655")
    assert workshop.good_pieces("Clip") == 0
    assert workshop.fit_of("Clip") == "fit_confirmed"


def test_patch_correction_zero_clear_and_undo(workshop: Workshop) -> None:
    printed = workshop.observed("Pin", started="18:00", ended="19:00")
    first = workshop.confirm(printed, lines=[workshop.line("Black A", "24")])
    corrected = workshop.send(
        printed,
        "confirm",
        patch=True,
        lines=[{"grams": "18"}],
        corrects=first["settlement_number"],
    ).json()
    assert corrected["owner_result"] == "good"
    assert workshop.net("Black A") == 165
    assert workshop.undo(corrected["undo_id"]).is_success
    assert workshop.net("Black A") == 159
    for value in ("0", None):
        result = workshop.send(
            printed,
            "confirm",
            patch=True,
            lines=[{"grams": value}],
            corrects=workshop.get(printed)["settlement_number"],
        ).json()
        assert result["usage_lines"][0]["grams"] == value
        assert result["usage_lines"][0]["spool_id"] == str(workshop.spools["Black A"])


def test_two_confirmations_cannot_both_book(workshop: Workshop) -> None:
    printed = workshop.observed("Pin", started="18:00", ended="19:00")
    version = workshop.get(printed)["version"]

    def confirm(grams: str) -> int:
        response = workshop.client.post(
            f"{ATTEMPTS}/{printed}/confirm",
            headers=key(),
            json={
                "version": version,
                "result": "good",
                "patch": True,
                "lines": [workshop.line("Black A", grams)],
            },
        )
        return int(response.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(confirm, ["24", "18"])) == [200, 409]
    assert workshop.net("Black A") in (159, 165)


def _unscheduled(workshop: Workshop) -> UUID:
    workshop.model("Clip")
    plate = workshop.plate("Clip", "01", "24", copies=4)
    with workshop.factory.begin() as session:
        run = RunRow(plate_id=plate, copy_number=1, is_demo=False)
        session.add(run)
        session.flush()
        return run.id


@pytest.mark.parametrize("started", [True, False])
def test_record_with_or_without_a_start(workshop: Workshop, started: bool) -> None:
    run = _unscheduled(workshop)
    url = f"/api/v1/planner/runs/{run}/record"
    body = {"action": "good"}
    if started:
        first = workshop.client.post(url, headers=key(), json={"action": "started"}).json()
        assert first["state"] == "running" and first["started_at"]
        body["attempt_id"] = first["id"]
        assert workshop.net("Black A") == 183
    headers = key()
    saved = workshop.client.post(url, headers=headers, json=body).json()
    assert saved["planned_run_id"] == str(run)
    assert saved["owner_result"] == "good"
    if started:
        assert saved["id"] == body["attempt_id"]
    assert workshop.client.post(url, headers=headers, json=body).json()["id"] == saved["id"]
    assert workshop.good_pieces("Clip") == 4
    assert workshop.client.post(url, headers=key(), json={"action": "failed"}).status_code == 409


def test_record_refuses_a_different_attempt(workshop: Workshop) -> None:
    run = _unscheduled(workshop)
    other = workshop.log(None, status="started", outside_plan=True)
    response = workshop.client.post(
        f"/api/v1/planner/runs/{run}/record",
        headers=key(),
        json={"action": "failed", "attempt_id": other["id"]},
    )
    assert response.status_code == 409
    assert workshop.get(other["id"])["state"] == "running"


def test_live_disagreement_survives_late_telemetry(workshop: Workshop) -> None:
    printed = workshop.observed("Pin", 1, started="18:00")
    line = workshop.line("Black A", "12.345")
    saved = workshop.confirm(printed, "failed", patch=True, lines=[line])
    assert saved["state"] == "running"
    assert saved["waiting_because"] == "changed"
    assert not saved["usage_confirmed"]
    assert workshop.net("Black A") == 183
    workshop.end(printed, "19:00")
    form = workshop.client.get(f"{ATTEMPTS}/{printed}/form").json()
    assert form["proposal"]["result"] == "failed"
    assert form["proposal"]["before_the_end"]
    assert workshop.net("Black A") == 183
    workshop.confirm(printed, "failed", patch=True, lines=[line])
    assert workshop.net("Black A") == Decimal("170.655")


def test_unknown_spool_is_not_a_zero_or_a_debit(workshop: Workshop) -> None:
    logged = workshop.log(lines=[{"grams": "12.345"}])
    assert logged["usage_lines"][0]["spool_id"] is None
    assert logged["usage_lines"][0]["grams"] == "12.345"
    assert workshop.net("Black A") == 183
    row = str(uuid4())
    refusal = workshop.send(
        logged["id"],
        "confirm",
        patch=True,
        lines=[{"line_id": row, "grams": "1"}, {"line_id": row, "grams": "2"}],
    )
    assert refusal.status_code == 422
    assert workshop.get(logged["id"])["usage_lines"] == logged["usage_lines"]


def test_stale_draft_does_not_log(workshop: Workshop) -> None:
    before = workshop.everything()
    body = {"result": "good", "basis": "out-of-date"}
    response = workshop.client.post(ATTEMPTS, headers=key(), json=body)
    assert response.status_code == 409
    assert workshop.everything() == before
    draft = workshop.client.post(f"{ATTEMPTS}/draft-form", json={"result": "good"}).json()
    assert workshop.log("failed", basis=draft["basis"])["owner_result"] == "failed"


def test_untimed_log_keeps_an_unknown_split_without_guessing_a_debit(workshop: Workshop) -> None:
    saved = workshop.log(lines=[workshop.line("Black A", "12.345", part_after_unknown=True)])
    assert saved["started_at"] is saved["ended_after"] is None
    [line] = saved["usage_lines"]
    assert line["grams"] == "12.345"
    assert line["part_after_unknown"] and line["after_weigh_in_g"] is None
    assert workshop.net("Black A") == 183
    assert workshop.free("Black A").is_upper_bound
    assert workshop.undo(saved["undo_id"]).is_success
    assert workshop.net("Black A") == 183


def test_undo_is_still_on_the_print_after_reload(workshop: Workshop) -> None:
    # With no times, only an explicit split establishes what came off after the anchor.
    saved = workshop.log(lines=[workshop.line("Black A", "12.345", after_weigh_in_g="12.345")])
    assert saved["started_at"] is saved["ended_after"] is None
    assert workshop.net("Black A") == Decimal("170.655")
    page = workshop.client.get(f"/api/v1/printer/prints/{saved['id']}").json()
    assert page["attempt"]["undo"] == saved["undo"]
    assert page["attempt"]["event_id"] == saved["event_id"]
    assert workshop.undo(page["attempt"]["undo"]["id"]).is_success
    assert workshop.net("Black A") == 183


def test_repeat_has_the_same_history_and_no_new_undo(workshop: Workshop) -> None:
    attempt = workshop.observed("Pin", started="18:00", ended="19:00")
    line = workshop.line("Black A", "4")
    first = workshop.confirm(attempt, patch=True, lines=[line])
    before = workshop.everything()
    again = workshop.confirm(attempt, patch=True, lines=[line])
    assert first["undo"]["id"] == first["undo_id"]
    assert first["event_id"] is not None
    assert again == workshop.get(attempt) == first | {"undo_id": None}
    assert workshop.everything() == before


def test_usage_alone_does_not_finish_a_manual_start(workshop: Workshop) -> None:
    printed = workshop.log(None, status="started")
    updated = workshop.send(
        printed["id"], "confirm", patch=True, lines=[workshop.line("Black A", "3")]
    ).json()
    assert updated["state"] == "running"
    assert updated["owner_result"] is None
    assert workshop.net("Black A") == 183


def test_two_unallocated_lines_can_be_answered_separately(workshop: Workshop) -> None:
    first, second = str(uuid4()), str(uuid4())
    saved = workshop.log(
        started_at="18:00",
        ended_at="19:00",
        lines=[{"line_id": first, "grams": "12.345"}, {"line_id": second, "grams": "7"}],
    )
    assert workshop.net("Black A") == 183
    assert {row["line_id"]: row["grams"] for row in saved["usage_lines"]} == {
        first: "12.345",
        second: "7",
    }
    form = workshop.client.get(f"{ATTEMPTS}/{saved['id']}/form").json()
    assert {row["line_id"] for row in form["saved"]["lines"]} == {first, second}
    assert {row["line_id"] for row in form["lines"]} == {first, second}
    corrected = workshop.send(
        saved["id"],
        "confirm",
        patch=True,
        lines=[{"line_id": second, "spool_id": str(workshop.spools["Black A"])}],
        corrects=saved["settlement_number"],
    ).json()
    lines = {line["line_id"]: line for line in corrected["usage_lines"]}
    assert lines[first]["spool_id"] is None and lines[first]["grams"] == "12.345"
    assert lines[second]["grams"] == "7"
    assert workshop.net("Black A") == 176
    assert workshop.undo(corrected["undo_id"]).is_success
    assert workshop.get(saved["id"])["usage_lines"] == saved["usage_lines"]
    assert workshop.net("Black A") == 183


def test_editing_the_split_alone_is_undoable(workshop: Workshop) -> None:
    first, second = str(uuid4()), str(uuid4())
    saved = workshop.log(
        lines=[{"line_id": first, "grams": "8"}, {"line_id": second, "grams": "5"}]
    )
    changed = workshop.confirm(
        saved["id"],
        patch=True,
        lines=[{"line_id": first, "grams": "6"}, {"line_id": second, "grams": "7"}],
        corrects=saved["settlement_number"],
    )
    assert {row["line_id"]: row["grams"] for row in changed["usage_lines"]} == {
        first: "6",
        second: "7",
    }
    assert workshop.undo(changed["undo_id"]).is_success
    assert workshop.get(saved["id"])["usage_lines"] == saved["usage_lines"]
    assert workshop.net("Black A") == 183


def test_restoring_a_print_preserves_an_unfinished_split(workshop: Workshop) -> None:
    first, second = str(uuid4()), str(uuid4())
    saved = workshop.log(
        started_at="18:00",
        ended_at="19:00",
        lines=[{"line_id": first, "grams": "8"}, {"line_id": second, "grams": None}],
    )
    removed = workshop.send(saved["id"], "remove").json()
    assert workshop.undo(removed["undo_id"]).is_success
    restored = workshop.get(saved["id"])
    assert {row["line_id"]: row["grams"] for row in restored["usage_lines"]} == {
        first: "8",
        second: None,
    }
    assert workshop.net("Black A") == 183


def test_resolving_a_possible_duplicate_keeps_the_entries(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    workshop.confirm(observed, lines=[workshop.line("Black A", "6")])
    first, second = str(uuid4()), str(uuid4())
    logged = workshop.log(
        name="Test clip",
        started_at="19:00",
        ended_at="19:35",
        lines=[{"line_id": first, "grams": "8"}, {"line_id": second, "grams": "3"}],
    )
    assert logged["waiting_because"] == "same_print"
    proposal = workshop.form(logged["id"])["proposal"]
    assert {row["line_id"] for row in proposal["lines"]} == {first, second}

    separate = workshop.send(logged["id"], "not-the-same", other_attempt_id=str(observed))
    assert separate.is_success
    assert {row["line_id"]: row["grams"] for row in separate.json()["usage_lines"]} == {
        first: "8",
        second: "3",
    }
    assert workshop.net("Black A") == 177


def test_identified_lines_do_not_allow_two_bookings_of_the_same_spool(workshop: Workshop) -> None:
    before = workshop.everything()
    lines = [workshop.line("Black A", grams, line_id=str(uuid4())) for grams in ("3", "7")]
    response = workshop.client.post(
        ATTEMPTS, headers=key(), json={"result": "good", "lines": lines}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "duplicate_line"
    assert workshop.everything() == before


def test_run_record_checks_facts_before_creating_an_attempt(workshop: Workshop) -> None:
    url = f"/api/v1/planner/runs/{_unscheduled(workshop)}/record"
    before = workshop.everything()
    for change in (
        {"contents": [{"revision_id": str(uuid4())}] * 201},
        {"notes": "x" * 4001},
        {"lines": [{"grams": "-1"}]},
    ):
        response = workshop.client.post(url, headers=key(), json={"action": "good", **change})
        assert response.status_code == 422
        assert workshop.everything() == before
    saved = workshop.client.post(
        url, headers=key(), json={"action": "failed", "notes": "Layer shifted"}
    ).json()
    assert saved["notes"] == "Layer shifted"
    assert saved["owner_result"] == "failed"
    assert workshop.good_pieces("Clip") == 0


def test_complete_identified_patch_changes_only_one_allocation(workshop: Workshop) -> None:
    first, second = str(uuid4()), str(uuid4())
    saved = workshop.log(
        started_at="18:00",
        ended_at="19:00",
        lines=[{"line_id": first, "grams": "8"}, {"line_id": second, "grams": "5"}],
    )
    corrected = workshop.send(
        saved["id"],
        "confirm",
        patch=True,
        lines=[{"line_id": first, "spool_id": None, "channel": None, "grams": "6"}],
        corrects=saved["settlement_number"],
    )
    assert corrected.is_success, corrected.text
    rows = corrected.json()["usage_lines"]
    assert {row["line_id"]: row["grams"] for row in rows} == {first: "6", second: "5"}
    assert workshop.undo(corrected.json()["undo_id"]).is_success
    assert workshop.get(saved["id"])["usage_lines"] == saved["usage_lines"]


def test_usage_patch_keeps_the_failure_reported_during_printing(workshop: Workshop) -> None:
    printed = workshop.observed("Pin", 1, started="18:00")
    workshop.confirm(printed, "failed", patch=True, lines=[workshop.line("Black A", "8")])
    changed = workshop.send(printed, "confirm", patch=True, lines=[workshop.line("Black A", "5")])
    assert changed.is_success, changed.text
    proposal = workshop.form(printed)["proposal"]
    assert proposal["result"] == "failed"
    assert proposal["lines"][0]["grams"] == "5"
    assert proposal["before_the_end"]
    assert workshop.net("Black A") == 183


@pytest.mark.parametrize("include_white", [False, True])
def test_failure_reopens_only_inherited_estimates_and_undo_restores_them(
    workshop: Workshop,
    include_white: bool,
) -> None:
    workshop.model("Label")
    plate = workshop.two_colour_plate("Label", "01")
    printed = workshop.observed("Label", 1, 2, started="19:00", ended="20:00", plate_id=plate)
    workshop.leave_out_waste(printed)
    saved = workshop.confirm(
        printed,
        lines=[
            workshop.line("Black A", "2.1", provenance="slicer"),
            workshop.line("White", "4", channel=2),
        ],
    )
    white = workshop.net("White")
    assert workshop.net("Black A") == Decimal("180.9")

    if include_white:
        failed = workshop.confirm(
            printed,
            "failed",
            patch=True,
            corrects=saved["settlement_number"],
            lines=[workshop.line("White", "4", channel=2)],
        )
    else:
        failed = workshop.confirm(printed, "failed", patch=True)
    by_slot = {line["channel"]: line for line in failed["usage_lines"]}
    assert by_slot[1]["grams"] is None
    assert by_slot[2]["grams"] == "4"
    assert not failed["settlement_complete"]
    assert workshop.net("Black A") == 183
    assert workshop.net("White") == white
    assert workshop.undo(failed["undo_id"]).is_success
    assert workshop.get(printed)["usage_lines"] == saved["usage_lines"]
    assert workshop.net("Black A") == Decimal("180.9")
    assert workshop.net("White") == white


def test_patch_gives_an_old_row_an_id_without_adding_a_second_debit(workshop: Workshop) -> None:
    first, second = str(uuid4()), str(uuid4())
    saved = workshop.log(
        started_at="18:00",
        ended_at="19:00",
        lines=[workshop.line("Black A", "8"), {"line_id": second, "grams": "5"}],
    )
    corrected = workshop.confirm(
        saved["id"],
        patch=True,
        lines=[workshop.line("Black A", "6", line_id=first)],
        corrects=saved["settlement_number"],
    )
    assert {row["line_id"]: row["grams"] for row in corrected["usage_lines"]} == {
        first: "6",
        second: "5",
    }
    assert workshop.net("Black A") == 177


def test_new_line_cannot_exceed_the_limit_after_a_patch(workshop: Workshop) -> None:
    saved = workshop.log(lines=[{"line_id": str(uuid4()), "grams": None} for _ in range(64)])
    before = workshop.everything()
    refused = workshop.send(
        saved["id"],
        "confirm",
        patch=True,
        lines=[{"line_id": str(uuid4()), "grams": "2", "spool_id": None, "channel": None}],
        corrects=saved["settlement_number"],
    )
    assert refused.status_code == 422
    assert "64" in refused.json()["detail"]
    assert workshop.everything() == before


def test_two_blank_colours_keep_their_ids_through_a_manual_start(workshop: Workshop) -> None:
    first, second = str(uuid4()), str(uuid4())
    started = workshop.log(
        None,
        status="started",
        lines=[{"line_id": first, "grams": None}, {"line_id": second, "grams": None}],
    )
    assert {line["line_id"] for line in workshop.form(started["id"])["lines"]} == {first, second}
    done = workshop.confirm(
        started["id"], "good", patch=True, lines=[{"line_id": first, "grams": "5"}]
    )
    assert {line["line_id"]: line["grams"] for line in done["usage_lines"]} == {
        first: "5",
        second: None,
    }
    assert workshop.net("Black A") == 183


@pytest.mark.parametrize(("timed", "unknown"), [(True, False), (False, True), (False, False)])
def test_legacy_form_moves_one_debit_instead_of_copying_it(
    workshop: Workshop, timed: bool, unknown: bool
) -> None:
    from filamentry.printer.models import Attempt

    split = {"part_after_unknown": True} if unknown else {}
    times = {"started_at": "18:01", "ended_at": "18:40"} if timed else {}
    saved = workshop.log(lines=[workshop.line("Black A", "24", **split)], **times)
    _legacy_balance(workshop, not unknown, saved["id"])
    before = workshop.free("Black A")
    other = workshop.free("Black C")
    with workshop.factory.begin() as session:
        store_pushed_ledger(session)
        record = session.get_one(Attempt, UUID(saved["id"]))
        [original] = record.usage_lines
        assert "line_id" not in original
    _legacy_balance(workshop, not unknown, saved["id"])
    assert workshop.free("Black A") == before
    assert workshop.free("Black C") == other
    facts = workshop.form(saved["id"])
    [line] = facts["saved"]["lines"]
    assert line["line_id"] and facts["lines"][0]["line_id"] == line["line_id"]
    result = workshop.confirm(
        saved["id"], patch=True, lines=[workshop.line("Black C", "24", line_id=line["line_id"])]
    )
    assert len(result["usage_lines"]) == 1
    assert workshop.free("Black A").free_g == 9
    # A correction is not a new log. Keep the existing unsplit hold on the
    # replacement spool unless the owner actually answers the weighing.
    assert workshop.net("Black A") == 183
    if not unknown:
        assert workshop.net("Black C") == 152
        assert not any(h.print_id == UUID(saved["id"]) for h in workshop.free("Black C").holds)
    else:
        _unsplit(workshop, "Black C", 176, saved["id"])
    assert workshop.undo(result["undo_id"]).is_success
    _legacy_balance(workshop, not unknown, saved["id"])
    assert workshop.free("Black A") == before
    assert workshop.free("Black C") == other


def test_running_line_keeps_its_identity_when_the_spool_changes(workshop: Workshop) -> None:
    identity = str(uuid4())
    start = workshop.log(
        None, status="started", lines=[workshop.line("Black A", None, line_id=identity)]
    )
    assert workshop.form(start["id"])["lines"][0]["line_id"] == identity
    finished = workshop.confirm(
        start["id"],
        patch=True,
        lines=[workshop.line("Black C", "24", channel=None, line_id=identity)],
    )
    assert len(finished["usage_lines"]) == 1
    assert not workshop.is_held_whole("Black A")
    assert workshop.net("Black C") == 152


def test_two_black_spools_may_not_both_claim_one_estimate(workshop: Workshop) -> None:
    workshop.model("Label")
    plate = workshop.two_colour_plate("Label", "01")
    start = workshop.log(
        None,
        status="started",
        plate_id=str(plate),
        lines=[workshop.line("Black A", None), workshop.line("Black C", None, channel=2)],
    )
    form = workshop.form(start["id"])
    assert not any(line["estimate_g"] for line in form["lines"] if line["spool"])
    before = workshop.everything()
    refused = workshop.send(
        start["id"],
        "confirm",
        result="good",
        patch=True,
        lines=[
            {"line_id": line["line_id"], "grams": "2.1", "provenance": "predicted"}
            for line in form["lines"]
            if line["spool"]
        ],
    )
    assert refused.status_code == 422
    assert workshop.everything() == before


def test_owner_plate_estimate_is_not_actual_usage_after_failure(workshop: Workshop) -> None:
    workshop.model("Rim")
    plate = workshop.plate("Rim", "01", "24", duration_s=600)
    start = workshop.log(
        None, status="started", plate_id=str(plate), lines=[workshop.line("Black A", None)]
    )
    good = workshop.confirm(start["id"], patch=True)
    assert workshop.net("Black A") == 159
    assert good["usage_lines"][0]["provenance"] == "predicted"
    failed = workshop.confirm(start["id"], "failed", patch=True)
    assert failed["usage_lines"][0]["grams"] is None
    assert workshop.net("Black A") == 183
    assert workshop.free("Black A").new_plates_g == 0
    assert workshop.undo(failed["undo_id"]).is_success
    assert workshop.net("Black A") == 159


def test_unallocated_manual_use_leaves_free_stock_alone(workshop: Workshop) -> None:
    # 30 December: "A print logged by hand without a spool holds NO spool."
    before = {name: workshop.free(name) for name in workshop.spools}
    workshop.log(lines=[workshop.line(None, "24", channel=None)])
    assert {name: workshop.free(name) for name in workshop.spools} == before


def test_competing_report_only_holds_additional_spools(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    workshop.confirm(observed, lines=[workshop.line("Black A", "6")])
    before = workshop.free("Black A").new_plates_g
    logged = workshop.log(
        name="Test clip",
        started_at="19:00",
        ended_at="19:35",
        lines=[workshop.line("Black A", "6"), workshop.line("Black C", None, channel=2)],
    )
    assert logged["waiting_because"] == "same_print"
    assert workshop.free("Black A").new_plates_g == before
    assert workshop.is_held_whole("Black C")


def test_two_deliberate_channels_survive_start_and_done_without_a_form(workshop: Workshop) -> None:
    first, second = str(uuid4()), str(uuid4())
    start = workshop.log(
        None,
        status="started",
        lines=[
            workshop.line("Black A", None, channel=1, line_id=first),
            workshop.line("Black A", None, channel=2, line_id=second),
        ],
    )
    lines = workshop.form(start["id"])["saved"]["lines"]
    assert {(line["line_id"], line["channel"]) for line in lines} == {(first, 1), (second, 2)}
    finished = workshop.confirm(start["id"], patch=True)
    assert {line["line_id"] for line in finished["usage_lines"]} == {first, second}
    assert workshop.is_held_whole("Black A")


@pytest.mark.parametrize(("timed", "unknown"), [(True, False), (False, True), (False, False)])
def test_lost_legacy_log_reply_survives_upgrade_but_changed_inputs_conflict(
    workshop: Workshop,
    timed: bool,
    unknown: bool,
) -> None:
    from filamentry.core.idempotency import IdempotencyRecord, fingerprint
    from filamentry.printer.schemas import LogAttemptRequest
    from tests.test_printer_results_support import ATTEMPTS, key

    split = {"part_after_unknown": True} if unknown else {}
    headers = key()
    body = {
        "name": "Clip",
        "result": "good",
        "lines": [workshop.line("Black A", "24", **split)],
    }
    if timed:
        body.update(started_at=at("18:01").isoformat(), ended_at=at("18:40").isoformat())
    first = workshop.client.post(ATTEMPTS, json=body, headers=headers)
    assert first.status_code == 201
    _legacy_balance(workshop, not unknown, first.json()["id"])
    before = workshop.free("Black A")
    with workshop.factory.begin() as session:
        store_pushed_ledger(session)
        record = session.get_one(
            IdempotencyRecord, ("printer.log_attempt", headers["Idempotency-Key"])
        )
        original = LogAttemptRequest.model_validate(body).before_quick()
        assert original is not None
        record.fingerprint = fingerprint(original)
    _legacy_balance(workshop, not unknown, first.json()["id"])
    assert workshop.free("Black A") == before
    # The pushed version had no public line ID. Serializing the old shape
    # isn't an owner edit, so keep the original version as well.
    expected = first.json()
    [line] = expected["usage_lines"]
    line["line_id"] = None
    # The pushed version also predates the weighing ID. Its explicitly unknown
    # split must remain unknown, with no fabricated link to a current weighing.
    assert bool(line["weigh_in_id"]) == unknown
    line["weigh_in_id"] = None
    replay = workshop.client.post(ATTEMPTS, json=body, headers=headers)
    assert replay.status_code == 201 and replay.json() == expected
    for change in (
        {"outside_plan": True},
        {"lines": [workshop.line("Black A", "25", **split)]},
    ):
        assert (
            workshop.client.post(ATTEMPTS, json={**body, **change}, headers=headers).status_code
            == 409
        )
    assert workshop.free("Black A") == before
    _legacy_balance(workshop, not unknown, first.json()["id"])


def _legacy_balance(workshop: Workshop, deducted: bool, attempt_id: str) -> None:
    assert workshop.net("Black C") == 176
    if deducted:
        free = workshop.free("Black A")
        assert free.net_g == 159
        assert not any(h.print_id == UUID(attempt_id) for h in free.holds)
    else:
        _unsplit(workshop, "Black A", 183, attempt_id)


def _unsplit(workshop: Workshop, spool: str, expected: int, attempt_id: str) -> None:
    from filamentry.spools.free_filament_types import HeldAs

    free = workshop.free(spool)
    holds = [
        (h.held_as, h.grams) for h in free.holds if h.print_id == UUID(attempt_id) and h.counts
    ]
    assert (
        free.net_g == expected
        and free.is_upper_bound
        and free.free_g is None
        and free.new_plates_g == 0
    )
    assert holds == [(HeldAs.UNSPLIT_TOTAL, Decimal(24))]
