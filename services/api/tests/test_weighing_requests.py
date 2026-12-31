"""The complete requests compared by weighing-requests.spec.ts, with real database IDs."""

import json
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select

from filamentry.spools.free_filament_types import HeldAs
from filamentry.spools.models import WeighIn
from tests.filament_scene import at
from tests.test_printer_results_support import ATTEMPTS, Workshop, key
from tests.test_quick_scenes import phone

__all__ = ["phone"]
pytestmark = pytest.mark.postgres
REQUESTS = json.loads(
    (
        Path(__file__).resolve().parents[3]
        / "apps/web/src/app/shared/prints/result-form/weighing-requests.json"
    ).read_text()
)


@pytest.mark.parametrize(("initial", "action", "line_key"), REQUESTS["cases"])
def test_phone_request_against_ledger(
    phone: Workshop, initial: str, action: str, line_key: str
) -> None:
    with phone.factory.begin() as session:
        phone.spools["Black C"] = phone._scene(session).add("Black C", 100)
    weighing = phone.weigh("Black A", 90, "12:00")
    with phone.factory() as session:
        scale, earlier = session.scalars(
            select(WeighIn.id)
            .where(WeighIn.spool_id == phone.spools["Black A"])
            .order_by(WeighIn.place_at.desc())
        )
    fresh = initial == "new"
    body = dict(REQUESTS["log" if fresh else "patch"])
    if fresh:
        facts = phone.client.post(
            ATTEMPTS + "/draft-form", json={"result": "good", "outside_plan": True}
        ).json()
    else:
        choices: dict[str, dict[str, str | bool]] = {
            "zero": {"after_weigh_in_g": "0"},
            "amount": {"after_weigh_in_g": "6"},
            "unknown": {"part_after_unknown": True},
        }
        split = choices.get(initial, {})
        saved = phone.log(lines=[phone.line("Black A", "12.7", **split)])
        if action == "undo":
            phone.undo_weighing(weighing)
        facts = phone.form(saved["id"])
        body["version"] = facts["version"]
        question = facts["lines"][0]["question"]
        assert question["weigh_in_id"] == str(earlier if action == "undo" else scale)
        old = facts["saved"]["lines"][0]
        assert old.get("weigh_in_id") == (str(scale) if split else None)
        assert question["counted_after"] == (initial == "without")
    body["basis"] = facts["basis"]
    template = REQUESTS["lines"][line_key]
    if template:
        line = dict(template)
        line["spool_id"] = str(
            phone.spools[{"black-a": "Black A", "black-c": "Black C"}[line["spool_id"]]]
        )
        if "line_id" in line:
            line["line_id"] = facts["saved"]["lines"][0]["line_id"]
        if "weigh_in_id" in line:
            line["weigh_in_id"] = str(scale)
        body["lines"] = [line]
    if fresh:
        response = phone.client.post(ATTEMPTS, json=body, headers=key())
        assert response.status_code == 201, response.text
        if action == "undo":
            phone.undo_weighing(weighing)
    else:
        response = phone.send(saved["id"], "confirm", **body)
        assert response.is_success, response.text
    result = response.json()
    reopened = phone.form(result["id"])
    [stored] = reopened["saved"]["lines"]
    if action == "undo":
        assert reopened["lines"][0]["question"]["weigh_in_id"] == str(earlier)
    total = Decimal(13 if action == "total" else "12.7")
    assert Decimal(stored["grams"]) == total
    moved = action == "spool"
    target = "Black C" if moved else "Black A"
    assert stored["spool_id"] == str(phone.spools[target])
    unsplit = action == "no" or initial == "unknown" or (moved and initial in ("zero", "amount"))
    divided = initial in ("zero", "amount") and not unsplit
    deducted = (
        Decimal(0) if unsplit else (Decimal(6 if initial == "amount" else 0) if divided else total)
    )
    assert stored["part_after_unknown"] == unsplit
    assert stored["after_weigh_in_g"] == (str(deducted) if divided else None)
    if action == "no" or (not moved and (unsplit or divided)):
        assert stored["weigh_in_id"] == str(scale)
    else:
        assert stored["weigh_in_id"] is None
    for spool in ["Black A", "Black C"]:
        free = phone.free(spool)
        start = 90 if spool == "Black A" and action != "undo" else 100
        assert free.net_g == start - (deducted if spool == target else 0)
        holds = [
            (h.held_as, h.grams)
            for h in free.holds
            if h.print_id == UUID(result["id"]) and h.counts
        ]
        held = spool == target and (unsplit or (action == "undo" and divided))
        assert holds == ([(HeldAs.UNSPLIT_TOTAL, total - deducted)] if held else [])


def test_first_answer_on_an_existing_log_is_not_a_new_print(phone: Workshop) -> None:
    old = phone.log(None, name="Sleeve", status="finished")
    changed = phone.confirm(old["id"], patch=True, lines=[phone.line("Black A", "12.7")])
    assert phone.net("Black A") == 100
    assert phone.free("Black A").is_upper_bound
    assert changed["usage_lines"][0]["part_after_unknown"]


@pytest.mark.parametrize("legacy", [True, False])
def test_undo_then_edit_total_keeps_the_old_boundary_and_rejects_a_stale_answer(
    phone: Workshop, legacy: bool
) -> None:
    from tests.pushed_ledger import store_pushed_ledger

    weighing = phone.weigh("Black A", 90, "12:00")
    saved = phone.log(lines=[phone.line("Black A", "12.7", after_weigh_in_g="6")])
    [line] = saved["usage_lines"]
    if legacy:
        with phone.factory.begin() as session:
            store_pushed_ledger(session)
    phone.undo_weighing(weighing)
    [reopened] = phone.form(saved["id"])["saved"]["lines"]
    assert reopened["weigh_in_id"] == line["weigh_in_id"]
    assert phone.net("Black A") == 94
    refused = phone.send(
        saved["id"],
        "confirm",
        patch=True,
        lines=[
            {
                "line_id": line["line_id"],
                "after_weigh_in_g": "7",
                "weigh_in_id": line["weigh_in_id"],
            }
        ],
    )
    assert refused.status_code == 409, refused.text
    changed = phone.confirm(
        saved["id"], patch=True, lines=[{"line_id": line["line_id"], "grams": "13"}]
    )
    assert changed["usage_lines"][0]["weigh_in_id"] == line["weigh_in_id"]
    assert phone.net("Black A") == 94
    assert [(h.held_as, h.grams) for h in phone.free("Black A").holds if h.counts] == [
        (HeldAs.UNSPLIT_TOTAL, Decimal(7))
    ]


def test_undo_restores_the_second_of_two_equal_splits(phone: Workshop) -> None:
    from filamentry.spools.models import SettlementLine

    second = phone.weigh("Black A", 90, "12:00")
    saved = phone.log(lines=[phone.line("Black A", None, after_weigh_in_g="6")])
    [line] = saved["usage_lines"]
    assert phone.net("Black A") == 84
    phone.undo_weighing(second)
    first = phone.form(saved["id"])["lines"][0]["question"]["weigh_in_id"]
    assert first != line["weigh_in_id"]
    changed = phone.confirm(
        saved["id"],
        patch=True,
        lines=[{"line_id": line["line_id"], "after_weigh_in_g": "6", "weigh_in_id": first}],
    )
    assert changed["usage_lines"][0]["weigh_in_id"] == first
    assert phone.net("Black A") == 94
    undone = phone.undo(changed["undo_id"])
    assert undone.is_success, undone.text
    assert phone.net("Black A") == 94
    with phone.factory() as session:
        [restored] = session.scalars(
            select(SettlementLine).where(
                SettlementLine.attempt_id == UUID(saved["id"]),
                SettlementLine.superseded_by_id.is_(None),
            )
        )
        assert restored.grams is None and restored.after_weigh_in_g == 6
        assert str(restored.weigh_in_id) == line["weigh_in_id"]
        assert restored.split_at == at("12:00")


def _phone_change(phone: Workshop, print_id: str, change: str) -> dict[str, Any]:
    # Only replace identities and the date of the workshop. Keep every field
    # (including explicit nulls) exactly as the phone serialized it.
    facts = phone.form(print_id)
    body: dict[str, Any] = deepcopy(REQUESTS["changes"][change])
    body.update(version=facts["version"], basis=facts["basis"])
    [line] = body["lines"]
    line["spool_id"] = str(phone.spools["Black A"])
    if "line_id" in line:
        line["line_id"] = facts["saved"]["lines"][0]["line_id"]
    if "weigh_in_id" in line:
        line["weigh_in_id"] = facts["lines"][0]["question"]["weigh_in_id"]
    for field, value in body.get("times", {}).items():
        if value is not None:
            body["times"][field] = at(value[11:16]).isoformat()
    return body


def test_end_corrected_past_next_weighing_needs_a_split(
    phone: Workshop, monkeypatch: pytest.MonkeyPatch
) -> None:
    from filamentry.printer import print_times

    with monkeypatch.context() as clock:
        clock.setattr(print_times, "utc_now", lambda: at("11:00"))
        body = dict(REQUESTS["log"])
        body["basis"] = phone.client.post(
            ATTEMPTS + "/draft-form", json={"result": "good", "outside_plan": True}
        ).json()["basis"]
        body["lines"] = [
            {**REQUESTS["lines"]["new-unchanged"], "spool_id": str(phone.spools["Black A"])}
        ]
        created = phone.client.post(ATTEMPTS, json=body, headers=key())
        assert created.status_code == 201, created.text
    print_id = created.json()["id"]
    assert phone.net("Black A") == Decimal("87.3")
    assert phone.form(print_id)["lines"][0]["question"]["counted_after"]
    phone.weigh("Black A", 90, "12:00")
    assert phone.net("Black A") == 90
    changed = phone.send(print_id, "confirm", **_phone_change(phone, print_id, "endAfterWeighing"))
    assert changed.is_success, changed.text
    assert phone.net("Black A") == 90
    assert [(h.held_as, h.grams) for h in phone.free("Black A").holds if h.counts] == [
        (HeldAs.UNSPLIT_TOTAL, Decimal("12.7"))
    ]
    question = phone.form(print_id)["lines"][0]["question"]
    assert question and not question["counted_after"]


def test_explicit_unknown_whole_clears_a_saved_unsplit_total(phone: Workshop) -> None:
    saved = phone.log(lines=[phone.line("Black A", "12.7", part_after_unknown=True)])
    changed = phone.send(saved["id"], "confirm", **_phone_change(phone, saved["id"], "clearTotal"))
    assert changed.is_success, changed.text
    [line] = phone.form(saved["id"])["saved"]["lines"]
    assert line["grams"] is None
    assert line["part_after_unknown"]
    assert phone.net("Black A") == 100
    assert phone.is_held_whole("Black A")


def test_corrected_start_after_answered_weighing_clears_split(phone: Workshop) -> None:
    phone.weigh("Black A", 90, "12:00")
    saved = phone.log(
        started_at="10:00",
        ended_at="13:00",
        lines=[phone.line("Black A", "12.7", after_weigh_in_g="6")],
    )
    assert phone.net("Black A") == 84
    changed = phone.send(
        saved["id"], "confirm", **_phone_change(phone, saved["id"], "startAfterWeighing")
    )
    assert changed.is_success, changed.text
    [line] = changed.json()["usage_lines"]
    assert line["weigh_in_id"] is None and line["after_weigh_in_g"] is None
    assert not line["part_after_unknown"]
    assert phone.net("Black A") == Decimal("77.3")
    assert phone.form(saved["id"])["lines"][0]["question"] is None


def test_end_time_probe_does_not_inherit_the_unnumbered_lines_six_grams(phone: Workshop) -> None:
    phone.weigh("Black A", 90, "12:00")
    saved = phone.log(
        started_at="10:00",
        ended_at="13:00",
        lines=[phone.line("Black A", "12.7", channel=None, after_weigh_in_g="6")],
    )
    [line] = saved["usage_lines"]
    assert line["channel"] is None and line["after_weigh_in_g"] == "6"
    before = phone.everything()
    probe = _phone_change(phone, saved["id"], "endProbe")
    response = phone.client.post(f"{ATTEMPTS}/{saved['id']}/confirm/preview", json=probe)
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "weigh_in_during_print"
    assert response.json()["context"]["weigh_in_id"] == line["weigh_in_id"]
    assert phone.everything() == before
