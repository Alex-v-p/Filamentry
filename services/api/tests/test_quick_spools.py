"""Quick rules 2, 4 and 5. A scale says nothing about quality or pieces."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.filament import service as filament
from filamentry.filament.routes_apply import apply_weigh_in
from filamentry.filament.schemas_weighing import ApplyReading, WeighRequest, WeighResult
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import AttemptContentRow
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, NewSpool, SpoolDescription, WeighedWhen
from filamentry.spools.free_filament_types import AmountCertainty
from filamentry.spools.history_contracts import NotCountedReason
from tests.filament_scene import Scene, enclosure_scene, follow


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)
    return enclosure_scene(session)


def save(scene: Scene, spool: str, **values: object) -> WeighResult:
    request = WeighRequest.model_validate({"retain_uncounted": True, **values})
    return filament.save_weighing(scene.session, OWNER, scene.spools[spool], request, str(uuid4()))


@pytest.mark.postgres
def test_blank_scale_explains_the_field_and_does_not_write(scene: Scene) -> None:
    with pytest.raises(InvalidInputError) as error:
        save(scene, "Black A")
    [issue] = error.value.context["issues"]
    assert issue["field"] == "gross_g"
    assert issue["message"] == "Enter the weight on the scale."
    assert scene.free("Black A").net_g == 192


@pytest.mark.postgres
def test_scale_does_not_assume_zero_tare_and_undo_restores_unknown(scene: Scene) -> None:
    scene.add("Clear", None)
    raw = save(scene, "Clear", gross_g="600")
    assert raw.after.net_g is None and raw.not_counted is NotCountedReason.EMPTY_WEIGHT_UNKNOWN
    filament.undo(scene.session, OWNER, [raw.event_id])
    saved = save(scene, "Clear", gross_g="600", tare_g="200")
    assert saved.after.net_g == 400 and saved.measures is None
    filament.undo(scene.session, OWNER, [saved.event_id])
    assert scene.free("Clear").net_g is None


@pytest.mark.postgres
def test_below_empty_stays_raw_and_never_anchors(scene: Scene) -> None:
    saved = save(scene, "Black A", gross_g="180")
    assert saved.not_counted is not None
    assert saved.reading_net_g is None and saved.after.net_g == 192
    assert saved.measures is None
    filament.undo(scene.session, OWNER, [saved.event_id])
    assert scene.free("Black A").net_g == 192


@pytest.mark.postgres
def test_override_only_counts_for_the_same_reading(scene: Scene) -> None:
    with pytest.raises(ConflictError) as warning:
        save(scene, "Black A", gross_g="600")
    [issue] = warning.value.context["issues"]
    assert issue["kind"] == "warning" and issue["action"] == "Do it anyway"
    tokens = [issue["token"]]
    with pytest.raises(ConflictError):
        save(scene, "Black A", gross_g="601", override_tokens=tokens)
    assert scene.free("Black A").net_g == 192
    assert save(scene, "Black A", gross_g="600", override_tokens=tokens).after.net_g == 400


@pytest.mark.postgres
@pytest.mark.parametrize("changed", [True, False])
def test_running_or_changed_print_defaults_to_uncertain(scene: Scene, changed: bool) -> None:
    attempt = scene.start_print("Clip", 1)
    saved = save(
        scene,
        "Black A",
        gross_g="388",
        seen_attempt_id=uuid4() if changed else attempt.id,
        when=WeighedWhen.BEFORE if changed else None,
    )
    assert saved.not_counted is NotCountedReason.ORDER_UNKNOWN
    assert saved.after.net_g == 192 and not attempt.usage_confirmed


@pytest.mark.postgres
def test_old_client_gets_a_changed_question_but_weight_only_keeps_the_reading(scene: Scene) -> None:
    attempt = scene.start_print("Clip", 1)
    spool = scene.spools["Black A"]
    old = WeighRequest.model_validate({"gross_g": "388"})
    with pytest.raises(ConflictError) as changed:
        filament.save_weighing(scene.session, OWNER, spool, old, str(uuid4()))
    assert changed.value.code == "question_changed"
    assert changed.value.context["preview"]["question"] == "print_running"
    assert scene.free("Black A").net_g == 192

    quick = WeighRequest.model_validate({"gross_g": "388", "weight_only": True})
    saved = filament.save_weighing(scene.session, OWNER, spool, quick, str(uuid4()))
    assert saved.not_counted is NotCountedReason.ORDER_UNKNOWN
    assert saved.after.net_g == 192 and not attempt.usage_confirmed


@pytest.mark.postgres
@pytest.mark.parametrize("state", [AttemptState.SUCCEEDED, AttemptState.FAILED])
def test_old_explicit_yes_and_its_undo_only_change_weight_and_use(
    scene: Scene, state: AttemptState
) -> None:
    # Quick plan §2: a scale cannot establish the number of good or failed pieces.
    attempt = scene.end(scene.start_print("Clip", 1), state=state)
    part = AttemptContentRow(attempt_id=attempt.id, revision_id=uuid4(), copies=2)
    scene.session.add(part)
    scene.session.flush()
    request = WeighRequest.model_validate(
        {"gross_g": "369", "seen_attempt_id": attempt.id, "use_for_print": True}
    )
    saved = filament.save_weighing(
        scene.session, OWNER, scene.spools["Black A"], request, str(uuid4())
    )
    assert saved.saved_with and saved.saved_with.used_g == 23
    assert attempt.usage_confirmed and scene.free("Black A").net_g == 169
    assert attempt.state == state
    assert (attempt.owner_result, part.good, part.failed) == (None, None, None)
    filament.undo(scene.session, OWNER, [saved.event_id])
    assert not attempt.usage_confirmed and scene.free("Black A").net_g == 192
    assert attempt.state == state
    assert (attempt.owner_result, part.good, part.failed) == (None, None, None)


@pytest.mark.postgres
def test_explicit_mid_print_reading_never_claims_the_whole_use(scene: Scene) -> None:
    attempt = scene.start_print("Clip", 1)
    saved = save(scene, "Black A", gross_g="388", seen_attempt_id=attempt.id, when="after_start")
    assert saved.reading_net_g == 188 and saved.measures is None
    assert not attempt.usage_confirmed and scene.free("Black A").new_plates_g == 0


@pytest.mark.postgres
def test_use_is_separate_replayable_and_reversible_without_counting_pieces(scene: Scene) -> None:
    attempt = scene.end(scene.start_print("Clip", 1))
    part = AttemptContentRow(attempt_id=attempt.id, revision_id=uuid4(), copies=2)
    scene.session.add(part)
    scene.session.flush()
    saved = save(scene, "Black A", gross_g="369")
    assert saved.after.net_g == 169 and saved.saved_with is None
    assert not attempt.usage_confirmed and attempt.owner_result is None
    assert saved.measures and saved.measures.used_g == Decimal(23)
    request = ApplyReading.model_validate(saved.measures.model_dump())
    assert request.attempt_id == attempt.id
    key = str(uuid4())
    applied = apply_weigh_in(scene.session, OWNER, key, saved.weigh_in_id, request)
    assert applied == apply_weigh_in(scene.session, OWNER, key, saved.weigh_in_id, request)
    assert applied.used_g == 23 and applied.event_id != saved.event_id
    assert scene.free("Black A").net_g == 169
    assert attempt.usage_confirmed and attempt.usage_lines[0]["provenance"] == "measured"
    assert (attempt.owner_result, part.good, part.failed) == (None, None, None)
    filament.undo(scene.session, OWNER, [applied.event_id])
    assert not attempt.usage_confirmed and scene.free("Black A").net_g == 169
    filament.undo(scene.session, OWNER, [saved.event_id])
    assert scene.free("Black A").net_g == 192


@pytest.mark.postgres
@pytest.mark.parametrize("change", ["new_weight", "basis", "version", "undo"])
def test_stale_measurement_never_changes_a_print(scene: Scene, change: str) -> None:
    attempt = scene.end(scene.start_print("Clip", 1))
    saved = save(scene, "Black A", gross_g="369")
    assert saved.measures
    request = ApplyReading.model_validate(saved.measures.model_dump())
    if change == "new_weight":
        save(scene, "Black A", gross_g="368")
    elif change == "undo":
        filament.undo(scene.session, OWNER, [saved.event_id])
    elif change == "version":
        request.version += 1
    else:
        request.basis = "other"
    before = scene.free("Black A").net_g
    with pytest.raises(ConflictError):
        apply_weigh_in(scene.session, OWNER, str(uuid4()), saved.weigh_in_id, request)
    assert scene.free("Black A").net_g == before and not attempt.usage_confirmed


@pytest.mark.postgres
def test_two_simultaneous_blank_adds_have_unique_committed_identities(client: TestClient) -> None:
    ready = Barrier(2)
    keys = [str(uuid4()), str(uuid4())]

    def add(key: str, *, wait: bool = True) -> dict[str, Any]:
        if wait:
            ready.wait(timeout=10)
        response = client.post("/api/v1/spools", json={}, headers={"Idempotency-Key": key})
        assert response.status_code == 201
        created: dict[str, Any] = response.json()
        assert created["event_id"] and created["label"] and created["code"]
        for field in ("material", "colour_name", "colour_hex", "bought_net_g", "net_g"):
            assert created[field] is None
        return created

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(add, keys)
    for field in ("id", "code", "label", "event_id"):
        assert first[field] != second[field]
    assert add(keys[0], wait=False) == first
    undo = client.post(f"/api/v1/filament/undo/{first['event_id']}", json={"also": []})
    assert undo.status_code == 200
    assert client.get(f"/api/v1/spools/{second['id']}").json()["net_g"] is None


@pytest.mark.postgres
def test_copied_empty_weight_is_rough_until_confirmed(scene: Scene) -> None:
    scene.spools["Copy"] = spools.add_spool(
        scene.session,
        OWNER,
        NewSpool(
            SpoolDescription("Copy", "PETG"),
            NewReading(gross_g=Decimal(600), tare_g=Decimal(200)),
            tare_copied_from="Black A",
        ),
    )
    saved = save(scene, "Copy", gross_g="580")
    assert saved.after.net_g == 380 and saved.after.certainty is AmountCertainty.ROUGH
    assert saved.measures is None


@pytest.mark.postgres
def test_refusing_raw_storage_explains_below_empty_and_never_anchors(scene: Scene) -> None:
    with pytest.raises(InvalidInputError) as error:
        save(scene, "Black A", gross_g="180", retain_uncounted=False)
    assert error.value.context["issues"][0]["field"] == "gross_g"
    assert scene.free("Black A").net_g == 192


@pytest.mark.postgres
def test_new_stock_invalidates_a_heavier_override(scene: Scene) -> None:
    with pytest.raises(ConflictError) as warning:
        save(scene, "Black A", gross_g="600")
    token = warning.value.context["issues"][0]["token"]
    save(scene, "Black A", gross_g="390")
    with pytest.raises(ConflictError) as changed:
        save(scene, "Black A", gross_g="600", override_tokens=[token])
    assert changed.value.context["issues"][0]["token"] != token
    assert scene.free("Black A").net_g == 190


@pytest.mark.postgres
def test_weighing_inside_a_running_print_form_also_needs_placement(scene: Scene) -> None:
    attempt = scene.start_print("Clip", 1)
    saved = save(scene, "Black A", gross_g="388", for_attempt_id=attempt.id)
    assert saved.not_counted is NotCountedReason.ORDER_UNKNOWN
    assert saved.after.net_g == 192
    assert not attempt.usage_confirmed


@pytest.mark.postgres
@pytest.mark.parametrize("when", ["not_sure", "after_start"])
def test_missing_print_preview_and_count_only_refusal_keep_the_balance(
    scene: Scene, when: str
) -> None:
    request = WeighRequest.model_validate(
        {"gross_g": "350", "when": when, "seen_attempt_id": uuid4(), "weight_only": True}
    )
    preview = filament.preview_weighing(scene.session, scene.spools["Black A"], request)
    assert preview.not_counted is NotCountedReason.ORDER_UNKNOWN
    assert preview.reading_net_g is None and preview.delta_g is None
    assert preview.used_g is None and preview.measures is None
    request.retain_uncounted = False
    with pytest.raises(InvalidInputError) as refused:
        filament.save_weighing(scene.session, OWNER, scene.spools["Black A"], request, str(uuid4()))
    assert refused.value.code == "reading_not_counted"
    [issue] = refused.value.context["issues"]
    assert issue["field"] == "gross_g" and "timing" in issue["message"]
    assert scene.free("Black A").net_g == 192


@pytest.mark.postgres
def test_uncertain_timing_without_a_remaining_print_stays_raw(scene: Scene) -> None:
    saved = save(scene, "Black A", gross_g="350", when="not_sure")
    assert saved.not_counted is NotCountedReason.ORDER_UNKNOWN
    assert saved.after.net_g == 192 and saved.measures is None


@pytest.mark.postgres
def test_two_kinds_of_weight_are_refused_together(scene: Scene) -> None:
    with pytest.raises(InvalidInputError) as error:
        save(scene, "Black A", gross_g="390", stated_net_g="180")
    assert error.value.context["issues"][0]["code"] == "two_weights"
    assert scene.free("Black A").net_g == 192


@pytest.mark.postgres
def test_explicit_count_only_request_needs_a_tare(scene: Scene) -> None:
    scene.add("Clear", None)
    with pytest.raises(InvalidInputError) as error:
        save(scene, "Clear", gross_g="350", retain_uncounted=False)
    assert error.value.context["issues"][0]["field"] == "tare_g"
    assert scene.free("Clear").net_g is None


@pytest.mark.postgres
def test_reading_does_not_confirm_a_result_even_for_an_old_prompt(scene: Scene) -> None:
    attempt = scene.end(scene.start_print("Clip", 1))
    saved = save(scene, "Black A", gross_g="369", seen_attempt_id=attempt.id, use_for_print=True)
    assert saved.saved_with is None and saved.measures and saved.measures.used_g == 23
    assert attempt.owner_result is None and not attempt.usage_confirmed


@pytest.mark.postgres
def test_undoing_the_weight_first_keeps_applied_grams_once(scene: Scene) -> None:
    attempt = scene.end(scene.start_print("Clip", 1))
    saved = save(scene, "Black A", gross_g="369")
    assert saved.measures
    use = apply_weigh_in(
        scene.session,
        OWNER,
        str(uuid4()),
        saved.weigh_in_id,
        ApplyReading.model_validate(saved.measures.model_dump()),
    )
    filament.undo(scene.session, OWNER, [saved.event_id])
    assert scene.free("Black A").net_g == 169 and attempt.usage_confirmed
    filament.undo(scene.session, OWNER, [use.event_id])
    assert scene.free("Black A").net_g == 192 and not attempt.usage_confirmed


@pytest.mark.postgres
def test_clearing_descriptions_keeps_code_and_measured_stock(client: TestClient) -> None:
    created = client.post(
        "/api/v1/spools",
        json={
            "label": "Black A",
            "material": "PLA",
            "colour_name": "Black",
            "reading": {"gross_g": "600", "tare_g": "200"},
        },
    )
    assert created.status_code == 201
    spool = created.json()
    changed = client.put(
        f"/api/v1/spools/{spool['id']}",
        json={
            "version": spool["version"],
            "label": None,
            "material": None,
            "colour_name": None,
            "bought_net_g": None,
            "reading": None,
        },
    )
    assert changed.status_code == 200
    updated = changed.json()
    assert updated["label"] and updated["code"] == spool["code"] and updated["event_id"]
    assert Decimal(updated["net_g"]) == 400
    assert updated["material"] is None and updated["colour_name"] is None

    page = client.get(f"/api/v1/filament/spools/{spool['id']}").json()
    assert page["spool"]["material"] is None
    listing = client.get("/api/v1/filament").json()
    row = next(item for item in listing["items"] if item["spool"]["id"] == spool["id"])
    assert row["spool"]["material"] is None and Decimal(row["amount"]["net_g"]) == 400
    undo = client.post(f"/api/v1/filament/undo/{updated['event_id']}", json={"also": []})
    assert undo.status_code == 200
    restored = client.get(f"/api/v1/spools/{spool['id']}").json()
    assert restored["material"] == "PLA" and Decimal(restored["net_g"]) == 400
