"""Ledger effects for the phone flows. Count taps separately from entries on the keyboard.

Log, then Good or Failed takes two taps. A reported result or Done takes one.
Change, edit one amount, then Save takes two taps and one entry. Undo takes one tap.
Do it anyway adds one tap when a credible number needs checking.
Add a spool, then Save takes two taps without typing. Weigh, enter, Save takes two and one entry.
Use measured grams is one separate tap. A late swap takes three taps and one time entry before
any optional review. Only the resulting commands are exercised here. Browser specs count the taps.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.quick_contracts import ApplyWeighIn, ResultPatch
from filamentry.core.quick_contracts import UsageLine as Line
from filamentry.core.signals import Provenance
from filamentry.imports.contracts import EstimateState
from filamentry.printer import completion
from filamentry.printer.contracts import OwnerResult, WaitingBecause
from filamentry.printer.models import Attempt
from filamentry.printer.saved_form import waiting_form
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, NewSpool, WeighedWhen
from filamentry.spools.contracts import Settlement, SettlementResult
from filamentry.spools.history_contracts import NotCountedReason
from filamentry.spools.models import LedgerEntry, SettlementLine, WeighIn
from filamentry.spools.print_contracts import UsageMove
from tests.filament_scene import at, empty_scene
from tests.test_printer_results_support import Workshop, workshop
from tests.test_spools_support import (
    AFTER_PRINT,
    DURING_PRINT,
    PRINT_TIMES,
    STARTED_AT,
    add_spool,
    balance,
    count_events,
    hold,
    reserve,
    settle,
    stock_of,
    used,
    weigh,
)

__all__ = ["workshop"]

pytestmark = pytest.mark.postgres


def save(
    session: Session,
    attempt: UUID,
    body: ResultPatch,
    *,
    run: UUID | None = None,
    key: str | None = None,
    failed: bool = False,
) -> SettlementResult:
    lines = spools.usage_lines(session, attempt, body, failed=failed)
    booking = Settlement(
        attempt, run, PRINT_TIMES, lines, key or str(uuid4()), corrects=body.corrects, quick=body
    )

    return spools.settle_attempt(session, OWNER, booking)


def test_open_result_two_taps_then_choose_spools_without_charging_twice(session: Session) -> None:
    a = add_spool(session, "A", 100)
    b = add_spool(session, "B", 100)
    demo = add_spool(session, "Sample", 100, sample_code="Z-17")
    attempt = uuid4()
    blank = save(session, attempt, ResultPatch())
    [line] = blank.lines
    assert line.grams is None and line.spool_id is None and not blank.complete
    assert balance(session, a) == balance(session, b) == (100, 0, 0)
    assert balance(session, demo) == (100, 0, 100)

    total = ResultPatch(patch=True, corrects=1, lines=[Line(line_id=line.line_id, grams="12.345")])
    save(session, attempt, total)
    assert spools.attempt_usage(session, attempt).total_g == Decimal("12.345")
    assert balance(session, a) == balance(session, b) == (100, 0, 0)
    assert not session.scalar(select(LedgerEntry.id))
    filled = ResultPatch(patch=True, corrects=2, lines=[Line(line_id=line.line_id, spool_id=b)])
    saved = save(session, attempt, filled)
    assert saved.complete and saved.lines[0].line_id == line.line_id
    assert balance(session, a) == (100, 0, 100)
    assert balance(session, b) == (Decimal("87.655"), 0, Decimal("87.655"))


def test_identical_unallocated_lines_survive_patch_clear_zero_and_replay(session: Session) -> None:
    spool = add_spool(session, net_g=100)
    attempt = uuid4()
    body = ResultPatch(lines=[Line(grams="7"), Line(grams="7"), Line()])
    first = save(session, attempt, body, key="three-lines")
    assert not save(session, attempt, body, key="three-lines").changed
    a, b, c = first.lines
    assert len({a.line_id, b.line_id, c.line_id}) == 3
    assert spools.attempt_usage(session, attempt).total_is_minimum
    edit = ResultPatch(
        patch=True,
        corrects=1,
        lines=[
            Line(line_id=a.line_id, spool_id=spool, channel=1),
            Line(line_id=c.line_id, spool_id=spool, channel=2, grams="0"),
        ],
    )
    save(session, attempt, edit)
    assert balance(session, spool)[0] == 93
    untouched = save(session, attempt, ResultPatch(patch=True, corrects=2))
    assert not untouched.changed
    clear = ResultPatch(patch=True, corrects=2, lines=[Line(line_id=a.line_id, grams=None)])
    result = save(session, attempt, clear, key="clear-amount")
    assert {line.line_id: line.grams for line in result.lines} == {
        a.line_id: None,
        b.line_id: 7,
        c.line_id: 0,
    }
    assert balance(session, spool) == (100, 0, 0)
    assert len(spools.attempt_usage(session, attempt).history) == 3

    with pytest.raises(ConflictError, match="key") as refused:
        save(session, attempt, ResultPatch(patch=True, corrects=2), key="clear-amount")
    assert refused.value.code == "idempotency_key_reused"


def test_reject_foreign_duplicate_or_stale_lines_without_changing_stock(session: Session) -> None:
    spool = add_spool(session, net_g=100)
    attempt = uuid4()
    [line] = settle(session, attempt, [used(spool, 15)]).lines
    for changes, code in (
        ([Line(line_id=uuid4(), grams="1")], "line_outdated"),
        ([Line(line_id=line.line_id)] * 2, "duplicate_line"),
        ([Line(line_id=line.line_id, after_weigh_in_g="16")], "invalid_input"),
    ):
        with pytest.raises((ConflictError, InvalidInputError)) as error:
            save(session, attempt, ResultPatch(patch=True, corrects=1, lines=changes))
        assert error.value.code == code
        assert error.value.context["issues"][0]["field"].startswith("lines.")
    with pytest.raises(ConflictError) as stale:
        save(session, attempt, ResultPatch(patch=True, corrects=9, lines=[Line()]))
    assert stale.value.code == "settlement_outdated"
    with pytest.raises(ConflictError):
        save(session, attempt, ResultPatch(patch=True, corrects=9))
    with pytest.raises(InvalidInputError) as too_many:
        save(session, attempt, ResultPatch(patch=True, corrects=1, lines=[Line()] * 64))
    assert too_many.value.code == "too_many_lines"
    assert too_many.value.context["issues"][0]["field"] == "lines"
    assert balance(session, spool) == (85, 0, 85)


def test_one_tap_estimate_then_correction_and_undo_after_other_usage(session: Session) -> None:
    spool = add_spool(session, net_g=100)
    attempt, run = uuid4(), uuid4()
    reserve(session, hold(spool, run, 29, 24))
    assert balance(session, spool) == (100, 29, 71)
    estimate = Line(spool_id=spool, channel=1, grams="24", provenance=Provenance.SLICER)
    good = ResultPatch(lines=[estimate])
    saved = save(session, attempt, good, run=run, key="done-once")
    assert not save(session, attempt, good, run=run, key="done-once").changed
    assert balance(session, spool) == (76, 0, 76)
    assert stock_of(session, spool).estimated_since_g == 24

    patch = ResultPatch(
        patch=True, corrects=1, lines=[Line(line_id=saved.lines[0].line_id, grams="18")]
    )
    changed = save(session, attempt, patch, run=run)
    assert balance(session, spool) == (82, 0, 82)
    assert changed.lines[0].provenance is Provenance.MANUAL
    assert changed.event_id
    settle(session, uuid4(), [used(spool, 5)])
    spools.undo(session, OWNER, changed.event_id)
    assert balance(session, spool) == (71, 0, 71)
    assert stock_of(session, spool).estimated_since_g == 24
    assert spools.attempt_usage(session, attempt).lines[0].line_id == saved.lines[0].line_id


def test_failed_one_tap_parks_estimate_keeps_actual_and_holds(session: Session) -> None:
    spool = add_spool(session, net_g=100)
    attempt = uuid4()
    settle(session, attempt, [used(spool, 24, 1, provenance=Provenance.SLICER), used(spool, 2, 2)])
    failed = save(session, attempt, ResultPatch(patch=True, corrects=1), failed=True)
    assert [line.grams for line in failed.lines] == [None, 2]
    assert balance(session, spool) == (98, 0, 0)
    assert stock_of(session, spool).estimated_since_g == 0
    assert spools.attempt_usage(session, attempt).history[0].grams == 24


def test_warning_binds_to_values_and_current_balance_and_keeps_real_grams(session: Session) -> None:
    spool = add_spool(session, net_g=65)
    attempt = uuid4()
    body = ResultPatch(lines=[Line(spool_id=spool, grams="82")])
    with pytest.raises(ConflictError) as warning:
        save(session, attempt, body)
    [issue] = warning.value.context["issues"]
    assert issue["field"] == "lines.0.grams" and issue["action"] == "Do it anyway"
    assert "82 g" in issue["message"] and "65 g" in issue["message"]
    assert balance(session, spool) == (65, 0, 65)
    assert not session.scalar(select(SettlementLine.id))

    retry = body.model_copy(update={"override_tokens": [issue["token"]]})
    with pytest.raises(ConflictError):
        other = retry.model_copy(update={"lines": [Line(spool_id=spool, grams="83")]})
        save(session, attempt, other)
    settle(session, uuid4(), [used(spool, 1)])
    with pytest.raises(ConflictError) as stale:
        save(session, attempt, retry)
    fresh = stale.value.context["issues"][0]["token"]
    saved = save(session, attempt, retry.model_copy(update={"override_tokens": [fresh]}))
    assert saved.lines[0].grams == 82
    stock = stock_of(session, spool)
    assert stock.remaining_g == Decimal(0)
    assert stock.discrepancy_g == Decimal(18)
    assert stock.available_g == Decimal(0)
    assert saved.event_id
    spools.undo(session, OWNER, saved.event_id)
    assert balance(session, spool) == (64, 0, 64)


def test_quick_mid_print_total_waits_for_split_then_only_after_counts(session: Session) -> None:
    spool = add_spool(session, net_g=100)
    weigh(session, spool, 291, DURING_PRINT)
    attempt = uuid4()
    saved = save(session, attempt, ResultPatch(lines=[Line(spool_id=spool, grams="24")]))
    assert saved.lines[0].part_after_unknown
    assert balance(session, spool) == (90, 0, 66)
    change = Line(line_id=saved.lines[0].line_id, after_weigh_in_g="14")
    save(session, attempt, ResultPatch(patch=True, corrects=1, lines=[change]))
    assert balance(session, spool) == (76, 0, 76)
    weigh(session, spool, 277, AFTER_PRINT)
    assert balance(session, spool) == (76, 0, 76)


def test_add_unknown_in_two_taps_and_undo(client: TestClient, session: Session) -> None:
    response = client.post("/api/v1/spools", json={})
    assert response.status_code == 201
    saved = response.json()
    assert saved["code"] == saved["label"] == "U-01"
    assert all(saved[key] is None for key in ("material", "colour_name", "bought_net_g", "net_g"))
    assert saved["event_id"]
    assert client.get("/api/v1/spools").json()["items"][0]["material"] is None
    spools.undo(session, OWNER, UUID(saved["event_id"]))
    assert not spools.list_stock(session)


def test_unknown_codes_when_two_devices_save(session_factory: sessionmaker[Session]) -> None:
    def add(_: int) -> UUID:
        with session_factory.begin() as session:
            return spools.add_spool(session, OWNER, NewSpool())

    with ThreadPoolExecutor(2) as pool:
        ids = list(pool.map(add, range(2)))
    with session_factory() as session:
        assert {stock_of(session, one).code for one in ids} == {"U-01", "U-02"}


def test_raw_readings_never_make_a_negative_anchor(session: Session) -> None:
    spool = spools.add_spool(session, OWNER, NewSpool())
    raw = NewReading(gross_g=Decimal(190), retain_uncounted=True)
    first = spools.record_reading(session, OWNER, spool, raw)
    assert first.not_counted is NotCountedReason.EMPTY_WEIGHT_UNKNOWN
    below = spools.record_reading(session, OWNER, spool, replace(raw, tare_g=Decimal(200)))
    assert below.not_counted is NotCountedReason.BELOW_EMPTY_WEIGHT
    assert below.reading_net_g is None and balance(session, spool)[0] is None
    correction = spools.correct_tare(session, OWNER, spool, Decimal(150))
    assert balance(session, spool)[0] == 40
    assert correction.event_id
    spools.undo(session, OWNER, correction.event_id)
    assert balance(session, spool)[0] is None


def test_uncertain_timing_resolved_and_undone_after_a_newer_weight(session: Session) -> None:
    spool = add_spool(session, net_g=100)
    print_id = uuid4()
    settle(session, print_id, [used(spool, 10)])
    raw = NewReading(
        gross_g=Decimal(288),
        measured_at=AFTER_PRINT,
        during_attempt_id=print_id,
        when=WeighedWhen.NOT_SURE,
        retain_uncounted=True,
    )
    result = spools.record_reading(session, OWNER, spool, raw)
    assert result.weigh_in_id and result.not_counted is NotCountedReason.ORDER_UNKNOWN
    assert balance(session, spool)[0] == 90
    fixed = spools.place_reading(session, OWNER, result.weigh_in_id, WeighedWhen.AFTER_END)
    assert fixed.event_id and balance(session, spool)[0] == 87
    with pytest.raises(ConflictError):
        spools.place_reading(session, OWNER, result.weigh_in_id, WeighedWhen.BEFORE)
    weigh(session, spool, 281, AFTER_PRINT)
    spools.undo(session, OWNER, fixed.event_id)
    assert balance(session, spool)[0] == 80


def test_weigh_two_taps_then_apply_one_tap_without_result_or_second_debit(session: Session) -> None:
    scene = empty_scene(session)
    spool = scene.add("Black", 100)
    scene.load(1, "Black")
    print_record = scene.start_print("Clip", 1, started="10:00", seen="10:15")
    scene.end(print_record, "11:00")
    reading = NewReading(gross_g=Decimal(277), measured_at=at("11:30"), retain_uncounted=True)
    saved = spools.record_reading(session, OWNER, spool, reading)
    assert saved.weigh_in_id and saved.event_id
    assert not print_record.usage_confirmed and print_record.owner_result is None
    offer = spools.measured_use(session, saved.weigh_in_id)
    assert offer and offer.used_g == 23 and offer.attempt_id == print_record.id
    request = ApplyWeighIn(
        attempt_id=print_record.id, version=print_record.version, basis=offer.basis
    )
    with pytest.raises(ConflictError):
        completion.apply_weigh_in(
            session, OWNER, saved.weigh_in_id, request.model_copy(update={"basis": "old"}), "old"
        )
    with pytest.raises(ConflictError):
        completion.apply_weigh_in(
            session, OWNER, saved.weigh_in_id, request.model_copy(update={"version": 0}), "stale"
        )
    applied = completion.apply_weigh_in(session, OWNER, saved.weigh_in_id, request, "apply-once")
    again = completion.apply_weigh_in(session, OWNER, saved.weigh_in_id, request, "apply-once")
    assert again == applied
    assert print_record.owner_result is None and print_record.confirmed_at is None
    assert print_record.usage_confirmed
    assert print_record not in session.scalars(completion.to_confirm()).all()
    waiting = completion.to_confirm(include_missing_results=True)
    assert print_record in session.scalars(waiting).all()
    assert balance(session, spool)[0] == 77
    assert spools.attempt_usage(session, print_record.id).lines[0].provenance is Provenance.MEASURED
    assert spools.measured_use(session, saved.weigh_in_id) is None
    assert count_events(session, "ledger.consumed") == 1
    undone = completion.undo_measured_use(session, OWNER, applied.event_id)
    assert undone and undone.event_id
    redone = completion.undo_measured_use(session, OWNER, undone.event_id)
    assert redone and redone.event_id and print_record.usage_confirmed
    completion.undo_measured_use(session, OWNER, redone.event_id)
    assert not print_record.usage_confirmed and print_record.owner_result is None
    assert print_record in session.scalars(completion.to_confirm()).all()
    assert balance(session, spool)[0] == 77
    spools.undo(session, OWNER, saved.event_id)
    assert balance(session, spool)[0] == 100


def test_empty_detailed_confirmation_explains_how_to_leave_grams_open(session: Session) -> None:
    scene = empty_scene(session)
    record = scene.start_print("Clip", 1, started="10:00", seen="10:15")
    scene.end(record, "11:00")
    form = completion.Confirmation(result=OwnerResult.GOOD, lines=())
    with pytest.raises(InvalidInputError) as refused:
        completion.confirm(session, OWNER, record, form, "empty-list")
    assert refused.value.context["issues"][0]["field"] == "lines"
    assert record.owner_result is None and not record.usage_confirmed
    assert count_events(session, "ledger.consumed") == 0


def test_one_tap_quick_result_with_empty_lines_holds_stock_without_debit(session: Session) -> None:
    scene = empty_scene(session)
    spool = scene.add("Black", 100)
    scene.load(1, "Black")
    record = scene.start_print("Clip", 1, started="10:00", seen="10:15")
    scene.end(record, "11:00")
    form = completion.QuickConfirmation(result=OwnerResult.GOOD, request=ResultPatch(lines=[]))
    completion.confirm(session, OWNER, record, form, "blank-usage")
    [line] = spools.attempt_usage(session, record.id).lines
    assert record.owner_result == OwnerResult.GOOD and not record.settlement_complete
    assert line.grams is None and line.spool_id is None
    assert balance(session, spool) == (100, 0, 0)
    assert count_events(session, "ledger.consumed") == 1
    assert not session.scalar(select(LedgerEntry.id))


def test_one_tap_blank_failure_on_report_leaves_one_open_line(session: Session) -> None:
    scene = empty_scene(session)
    spool = scene.add("Black", 100)
    scene.load(1, "Black")
    attempt = scene.start_print("Clip", 1, started="10:00", seen="10:15")
    scene.end(attempt, "11:00")
    form = completion.QuickConfirmation(result=OwnerResult.FAILED, request=ResultPatch())
    completion.confirm(session, OWNER, attempt, form, "blank-failure")
    assert attempt.owner_result == OwnerResult.FAILED
    assert len(attempt.usage_lines) == 1 and attempt.usage_lines[0]["grams"] is None
    assert balance(session, spool)[-1] == 0


def test_upgrade_preserves_every_legacy_quantity_and_entry(session: Session) -> None:
    """Write through the original full-settlement API on the old schema, then upgrade in place."""
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory

    from tests.conftest import API_ROOT
    from tests.pushed_ledger import store_pushed_ledger

    scripts = ScriptDirectory.from_config(Config(str(API_ROOT / "alembic.ini")))
    revision = scripts.get_revision("0014_quick_ledger")
    assert revision is not None

    with Operations.context(MigrationContext.configure(session.connection())):
        revision.module.downgrade()
        a = add_spool(session, "A", 100)
        b = add_spool(session, "B", 65)
        c = add_spool(session, "C", None)
        d = add_spool(session, "D", 10)
        reserve(session, hold(a, uuid4(), 29, 24))
        attempt = uuid4()
        settle(session, attempt, [used(a, 24, provenance=Provenance.SLICER)])
        settle(session, attempt, [used(a, "18.125")], corrects=1)
        settle(session, uuid4(), [used(b, 82)])
        weigh(session, d, 207, DURING_PRINT)
        settle(session, uuid4(), [used(d, 6, after_weigh_in_g=2)])
        # Quick rules: "an update changes no shown amount". Seed the 0c8fa100
        # storage format and compare the unrounded amounts and individual holds.
        store_pushed_ledger(session)
        assert [balance(session, spool) for spool in (a, b, c, d)] == [
            (Decimal("81.875"), 29, Decimal("52.875")),
            (-17, 0, 0),
            (None, 0, None),
            (4, 0, 4),
        ]
        before = spools.list_stock(session)
        amounts_and_holds = spools.free_filament(session, (a, b, c, d))
        entries = select(LedgerEntry.__table__).order_by(LedgerEntry.id)
        original = session.execute(entries).all()
        revision.module.upgrade()
        from filamentry.spools.models import SettlementRow

        session.expire_all()
        assert all(
            {"before_quick": True} in row.opened_lines
            for row in session.scalars(select(SettlementRow))
        )
        session.expire_all()
        assert spools.list_stock(session) == before
        assert spools.free_filament(session, (a, b, c, d)) == amounts_and_holds
        assert session.execute(entries).all() == original

        # Exercise the entire joined upgrade on populated tables. Keep the independent
        # 0014 assertions above, including the write through the former unique index.
        chain = list(scripts.iterate_revisions("0020_page_read_indexes", "0013_trial_uploads"))
        assert [row.revision[:4] for row in reversed(chain)] == [f"{i:04}" for i in range(14, 21)]
        session.flush()
        for row in chain:
            row.module.downgrade()
        assert session.execute(entries).all() == original
        for row in reversed(chain):
            row.module.upgrade()
        session.expire_all()
        assert spools.list_stock(session) == before
        assert spools.free_filament(session, (a, b, c, d)) == amounts_and_holds
        assert session.execute(entries).all() == original


def test_unknown_material_is_not_a_match_even_after_weighing(session: Session) -> None:
    spool = spools.add_spool(session, OWNER, NewSpool())
    spools.record_reading(session, OWNER, spool, NewReading(rough_net_g=Decimal(100)))
    stock = spools.stock_for_plan(session, planned_runs=[])[spool]
    assert stock.new_g == 0
    with pytest.raises(ConflictError) as refused:
        reserve(session, hold(spool, uuid4(), 29, 24))
    assert refused.value.code == "material_unknown"
    assert balance(session, spool) == (100, 0, 100)


def test_partial_description_and_reading_undo_together(
    client: TestClient, session: Session
) -> None:
    created = client.post("/api/v1/spools", json={"label": "Mystery"}).json()
    spool = UUID(created["id"])
    change = {"version": created["version"], "material": "PLA", "reading": {"rough_net_g": "91"}}
    edited = client.put(f"/api/v1/spools/{spool}", json=change).json()
    assert (edited["material"], edited["label"], edited["net_g"]) == ("PLA", "Mystery", "91")
    spools.undo(session, OWNER, UUID(edited["event_id"]))
    assert stock_of(session, spool).material is None
    assert balance(session, spool)[0] is None


def test_heavier_requires_current_token_and_raw_timing_needs_no_print(session: Session) -> None:
    spool = add_spool(session, net_g=100)
    unknown = NewReading(gross_g=Decimal(350), when=WeighedWhen.NOT_SURE, retain_uncounted=True)
    raw = spools.record_reading(session, OWNER, spool, unknown)
    assert raw.not_counted is NotCountedReason.ORDER_UNKNOWN
    heavier = replace(unknown, when=None)
    with pytest.raises(ConflictError) as warning:
        spools.record_reading(session, OWNER, spool, heavier)
    assert balance(session, spool)[0] == 100
    token = warning.value.context["issues"][0]["token"]
    agreed = replace(heavier, override_tokens=(token,))
    with pytest.raises(ConflictError):
        spools.record_reading(session, OWNER, spool, replace(agreed, gross_g=Decimal(349)))
    saved = spools.record_reading(session, OWNER, spool, agreed)
    assert saved.net_g == 149
    assert count_events(session, "spool.weighed") == 2


def test_a_late_mid_print_reading_stays_raw_until_placed(session: Session) -> None:
    spool = add_spool(session, net_g=100)
    attempt = uuid4()
    settle(session, attempt, [used(spool, 24)])
    reading = NewReading(gross_g=Decimal(291), measured_at=DURING_PRINT, retain_uncounted=True)
    raw = spools.record_reading(session, OWNER, spool, reading)
    assert raw.weigh_in_id and raw.not_counted is NotCountedReason.ORDER_UNKNOWN
    assert balance(session, spool) == (76, 0, 76)
    fixed = spools.place_reading(
        session, OWNER, raw.weigh_in_id, WeighedWhen.AFTER_START, attempt_id=attempt
    )
    assert fixed.is_latest and balance(session, spool) == (90, 0, 66)
    assert spools.attempt_usage(session, attempt).total_g == 24


def test_measured_use_refuses_stale_or_ambiguous_evidence(session: Session) -> None:
    scene = empty_scene(session)
    spool = scene.add("Black", 100)
    scene.load(1, "Black")
    record = scene.start_print("Clip", 1, started="10:00", seen="10:15")
    scene.end(record, "11:00")
    gross = NewReading(gross_g=Decimal(277), measured_at=at("12:00"), retain_uncounted=True)
    saved = spools.record_reading(session, OWNER, spool, gross)
    assert saved.weigh_in_id
    offer = spools.measured_use(session, saved.weigh_in_id)
    assert offer
    request = ApplyWeighIn(attempt_id=record.id, version=record.version, basis=offer.basis)
    second = scene.start_print("Ring", 1, started="11:15", seen="11:20")
    scene.end(second, "11:30")
    assert spools.measured_use(session, saved.weigh_in_id) is None
    with pytest.raises(ConflictError) as changed:
        completion.apply_weigh_in(session, OWNER, saved.weigh_in_id, request, "old-offer")
    assert changed.value.code == "print_not_measured"
    assert not record.usage_confirmed and balance(session, spool)[0] == 77


def test_measurement_leaves_other_spool_and_result_untouched(session: Session) -> None:
    scene = empty_scene(session)
    a = scene.add("Black", 100)
    b = scene.add("White", 100)
    scene.load(1, "Black")
    scene.load(2, "White")
    record = scene.start_print("Clip", 1, 2, started="10:00", seen="10:15")
    scene.end(record, "11:00")
    scene.confirm(record, {"Black": None, "White": "5"})
    before = record.owner_result
    reading = NewReading(gross_g=Decimal(277), measured_at=at("11:30"), retain_uncounted=True)
    saved = spools.record_reading(session, OWNER, a, reading)
    assert saved.weigh_in_id
    offer = spools.measured_use(session, saved.weigh_in_id)
    assert offer
    request = ApplyWeighIn(attempt_id=record.id, version=record.version, basis=offer.basis)
    applied = completion.apply_weigh_in(session, OWNER, saved.weigh_in_id, request, "apply-two")
    assert spools.attempt_usage(session, record.id).total_g == 28
    assert (balance(session, a)[0], balance(session, b)[0]) == (77, 95)
    assert record.owner_result == before
    completion.undo_measured_use(session, OWNER, applied.event_id)
    assert spools.attempt_usage(session, record.id).total_g == 5
    assert record.owner_result == before and balance(session, b)[0] == 95


def test_one_good_tap_accepts_only_one_matching_plate_estimate(session: Session) -> None:
    scene = empty_scene(session)
    spool = scene.add("Black", 100)
    scene.load(1, "Black")
    record = scene.start_print("Clip", 1, started="10:00", seen="10:15")
    record.start_estimates = [
        {
            "need": {
                "channel": 1,
                "material": "PETG",
                "colour_name": "Black",
                "colour_hex": None,
                "grams": "24",
            },
            "provenance": Provenance.SLICER,
            "state": EstimateState.CURRENT,
            "waste_missing": True,
        }
    ]
    scene.end(record, "11:00")
    good = completion.QuickConfirmation(result=OwnerResult.GOOD, request=ResultPatch())
    completion.confirm(session, OWNER, record, good, "accept-estimate")
    [line] = spools.attempt_usage(session, record.id).lines
    assert line.grams == 24 and line.provenance is Provenance.SLICER and line.waste_missing
    assert balance(session, spool)[0] == 76

    failed = completion.QuickConfirmation(result=OwnerResult.FAILED, request=ResultPatch())
    completion.confirm(session, OWNER, record, failed, "actually-failed")
    [corrected] = spools.attempt_usage(session, record.id).lines
    assert corrected.line_id == line.line_id and corrected.grams is None
    assert corrected.estimate_g == 24 and balance(session, spool) == (100, 0, 0)


def test_overdraw_correction_warns_about_the_full_new_amount(session: Session) -> None:
    spool = add_spool(session, net_g=65)
    attempt = uuid4()
    [line] = settle(session, attempt, [used(spool, 24)]).lines
    change = ResultPatch(patch=True, corrects=1, lines=[Line(line_id=line.line_id, grams="82")])
    with pytest.raises(ConflictError) as warning:
        save(session, attempt, change)
    assert "82 g" in warning.value.detail and "65 g" in warning.value.detail
    assert balance(session, spool) == (41, 0, 41)


def test_appending_an_identical_pending_line_keeps_the_older_id(session: Session) -> None:
    attempt = uuid4()
    [line] = save(session, attempt, ResultPatch(lines=[Line(grams="7")])).lines
    appended = save(session, attempt, ResultPatch(patch=True, corrects=1, lines=[Line(grams="7")]))
    assert len({one.line_id for one in appended.lines}) == 2
    assert spools.attempt_usage(session, attempt).history == ()
    assert appended.event_id
    spools.undo(session, OWNER, appended.event_id)
    [restored] = spools.attempt_usage(session, attempt).lines
    assert restored.line_id == line.line_id


def test_saving_only_grams_does_not_confirm_a_reported_success(session: Session) -> None:
    scene = empty_scene(session)
    spool = scene.add("Black", 100)
    scene.load(1, "Black")
    record = scene.start_print("Clip", 1, started="10:00", seen="10:15")
    scene.end(record, "11:00")
    usage = ResultPatch(patch=True, lines=[Line(spool_id=spool, channel=1, grams="11")])
    completion.confirm(session, OWNER, record, completion.QuickConfirmation(request=usage), "grams")
    assert record.usage_confirmed and balance(session, spool)[0] == 89
    assert record.owner_result is None and record.confirmed_at is None


def test_weighing_during_a_live_print_with_no_answer_is_raw(session: Session) -> None:
    scene = empty_scene(session)
    spool = scene.add("Black", 100)
    scene.load(1, "Black")
    record = scene.start_print("Clip", 1, started="10:00", seen="10:15")
    raw = NewReading(gross_g=Decimal(282), measured_at=at("10:10"), retain_uncounted=True)
    saved = spools.record_reading(session, OWNER, spool, raw)
    assert saved.not_counted is NotCountedReason.ORDER_UNKNOWN
    assert balance(session, spool)[0] == 100
    assert saved.weigh_in_id and spools.measured_use(session, saved.weigh_in_id) is None
    with pytest.raises(InvalidInputError):
        spools.place_reading(session, OWNER, saved.weigh_in_id, WeighedWhen.NOT_SURE)
    assert not record.usage_confirmed and record.owner_result is None


def test_add_missing_tare_with_a_description_then_undo(
    client: TestClient, session: Session
) -> None:
    raw = client.post("/api/v1/spools", json={"reading": {"gross_g": "600"}}).json()
    spool = UUID(raw["id"])
    assert raw["net_g"] is None
    body = {"version": raw["version"], "colour_name": "Black", "reading": {"tare_g": "200"}}
    counted = client.put(f"/api/v1/spools/{spool}", json=body).json()
    assert counted["net_g"] == "400" and counted["saved_tare_g"] == "200"
    spools.undo(session, OWNER, UUID(counted["event_id"]))
    assert stock_of(session, spool).colour_name is None and balance(session, spool)[0] is None


def test_late_move_returns_its_undo_and_keeps_both_pending_lines(session: Session) -> None:
    a = add_spool(session, "A", 100)
    b = add_spool(session, "B", 100)
    attempt = uuid4()
    body = ResultPatch(lines=[Line(spool_id=a, grams="10"), Line(grams="7"), Line(grams="7")])
    saved = save(session, attempt, body)
    pending = {line.line_id for line in saved.lines if line.spool_id is None}
    [moved] = spools.move_usage(session, OWNER, [UsageMove(attempt, 1, a, b)], "move-once")
    assert moved.event_id
    assert {line.line_id for line in moved.lines if line.spool_id is None} == pending
    assert (balance(session, a)[0], balance(session, b)[0]) == (100, 90)
    [again] = spools.move_usage(session, OWNER, [UsageMove(attempt, 1, a, b)], "move-once")
    assert not again.changed and again.event_id == moved.event_id
    spools.undo(session, OWNER, moved.event_id)
    assert (balance(session, a)[0], balance(session, b)[0]) == (90, 100)
    assert spools.attempt_usage(session, attempt).total_g == 24


def test_warning_leaves_the_report_and_reservation_untouched_until_accepted(
    session: Session,
) -> None:
    scene = empty_scene(session)
    spool = scene.add("Black", 65)
    scene.load(1, "Black")
    scene.reserve("Black", "Clip", "29", "24")
    record = scene.start_print("Clip", 1, started="10:00", seen="10:15", run="Clip")
    scene.end(record, "11:00")
    request = ResultPatch(
        version=record.version, lines=[Line(spool_id=spool, channel=1, grams="82")]
    )
    before = balance(session, spool)
    good = completion.QuickConfirmation(result=OwnerResult.GOOD, request=request)
    with pytest.raises(ConflictError) as warning:
        completion.confirm(session, OWNER, record, good, "warn")
    assert record.owner_result is None and not record.usage_confirmed
    assert balance(session, spool) == before
    token = warning.value.context["issues"][0]["token"]
    retry = replace(good, request=request.model_copy(update={"override_tokens": [token]}))
    completion.confirm(session, OWNER, record, retry, "accepted")
    stock = stock_of(session, spool)
    assert record.owner_result == OwnerResult.GOOD and stock.reserved_g == 0
    assert stock.remaining_g == Decimal(0)
    assert stock.discrepancy_g == Decimal(17)
    assert stock.available_g == Decimal(0)
    assert spools.attempt_usage(session, record.id).total_g == 82


def test_cannot_undo_over_a_later_correction(session: Session) -> None:
    spool = add_spool(session, net_g=100)
    attempt = uuid4()
    initial = save(session, attempt, ResultPatch(lines=[Line(spool_id=spool, grams="24")]))
    assert initial.event_id
    edit = Line(line_id=initial.lines[0].line_id, grams="18")
    save(session, attempt, ResultPatch(patch=True, corrects=1, lines=[edit]))
    with pytest.raises(ConflictError) as blocked:
        spools.undo(session, OWNER, initial.event_id)
    assert blocked.value.code == "cannot_be_undone"
    assert balance(session, spool) == (82, 0, 82)


def test_one_total_for_two_reported_slots_has_no_invented_allocations(session: Session) -> None:
    scene = empty_scene(session)
    a = scene.add("Black", 100)
    b = scene.add("White", 100)
    scene.load(1, "Black")
    scene.load(2, "White")
    record = scene.start_print("Clip", 1, 2, started="10:00", seen="10:15")
    scene.end(record, "11:00")
    usage = ResultPatch(lines=[Line(grams="12.345")])
    good = completion.QuickConfirmation(result=OwnerResult.GOOD, request=usage)
    completion.confirm(session, OWNER, record, good, "whole-print")
    report = spools.attempt_usage(session, record.id)
    assert report.total_g == Decimal("12.345") and not report.total_is_minimum
    assert len(report.lines) == 1 and report.lines[0].spool_id is None
    assert balance(session, a) == balance(session, b) == (100, 0, 0)


def test_known_spool_unknown_use_gives_only_an_upper_bound(session: Session) -> None:
    spool = add_spool(session, net_g=100)
    attempt = uuid4()
    save(session, attempt, ResultPatch(lines=[Line(spool_id=spool)]))
    stock = stock_of(session, spool)
    assert stock.is_upper_bound and stock.remaining_g is None and stock.net_g == 100
    assert stock.available_g == 0
    assert spools.attempt_usage(session, attempt).total_g is None
    weigh(session, spool, 271, AFTER_PRINT)
    assert stock_of(session, spool).remaining_g == 70
    assert spools.attempt_usage(session, attempt).total_g is None


def test_a_blank_weighing_explains_the_missing_scale_value(session: Session) -> None:
    spool = add_spool(session, net_g=100)
    with pytest.raises(InvalidInputError) as missing:
        spools.record_reading(session, OWNER, spool, NewReading(retain_uncounted=True))
    [issue] = missing.value.context["issues"]
    assert issue["field"] == "gross_g" and issue["message"] == "Enter the weight on the scale."
    assert count_events(session, "spool.weighed") == 0 and balance(session, spool)[0] == 100


def test_undo_never_replaces_unrecorded_newer_usage(session: Session) -> None:
    spool = add_spool(session, net_g=100)
    attempt = uuid4()
    initial = save(session, attempt, ResultPatch(lines=[Line(spool_id=spool, grams="24")]))
    assert initial.event_id
    later = Settlement(
        attempt, None, PRINT_TIMES, (used(spool, 15),), "later", corrects=1, record_event=False
    )
    spools.settle_attempt(session, OWNER, later)
    with pytest.raises(ConflictError) as changed:
        spools.undo(session, OWNER, initial.event_id)
    assert changed.value.code == "cannot_be_undone"
    assert balance(session, spool) == (85, 0, 85)


def test_quick_weighing_undo_leaves_an_independent_newer_anchor(session: Session) -> None:
    spool = add_spool(session, net_g=100)
    first = NewReading(gross_g=Decimal(290), measured_at=DURING_PRINT, retain_uncounted=True)
    saved = spools.record_reading(session, OWNER, spool, first)
    assert saved.event_id
    weigh(session, spool, 271, AFTER_PRINT)
    undone = spools.undo(session, OWNER, saved.event_id)
    assert undone.event_id and balance(session, spool) == (70, 0, 70)
    spools.undo(session, OWNER, undone.event_id)
    assert balance(session, spool) == (70, 0, 70)


def test_edit_one_waiting_answer_then_count_both_only_after_review(workshop: Workshop) -> None:
    other = workshop.observed("Label", 2, started="18:20", ended="18:50")
    workshop.confirm(other, lines=[workshop.line("White", "5", channel=2)])
    a, b = workshop.spools["Black A"], workshop.spools["Black C"]
    logged = workshop.log(
        name="Clip",
        printer_id=str(workshop.printer_id),
        started_at="18:01",
        ended_at="18:40",
        lines=[
            workshop.line("Black A", "5", channel=None),
            workshop.line("Black C", "7", channel=None),
        ],
    )
    assert logged["waiting_because"] == "same_print"
    with workshop.factory.begin() as session:
        attempt = session.get_one(Attempt, UUID(logged["id"]))
        edit = Line(spool_id=a, grams="6")
        repeated = ResultPatch(patch=True, lines=[edit, edit])
        with pytest.raises(InvalidInputError) as duplicate:
            completion.confirm(
                session, OWNER, attempt, completion.QuickConfirmation(request=repeated), "repeat-a"
            )
        assert duplicate.value.code == "duplicate_line"
        form = completion.QuickConfirmation(request=ResultPatch(patch=True, lines=[edit]))
        completion.confirm(session, OWNER, attempt, form, "edit-waiting")
        kept = waiting_form(attempt)
        assert kept and kept.lines and kept.result == OwnerResult.GOOD
        assert {line.spool_id: line.grams for line in kept.lines} == {a: Decimal(6), b: Decimal(7)}
        assert attempt.waiting_because == WaitingBecause.SAME_PRINT
        assert not session.scalar(select(LedgerEntry.id).where(LedgerEntry.spool_id.in_([a, b])))

    assert (
        workshop.send(logged["id"], "not-the-same", other_attempt_id=str(other)).status_code == 200
    )
    with workshop.factory() as session:
        assert balance(session, a)[0] == 177
        assert balance(session, b)[0] == 169


def test_spool_only_patch_moves_the_minimum_and_one_entry_can_finish_it(session: Session) -> None:
    a = add_spool(session, "A", 100)
    b = add_spool(session, "B", 100)
    weigh(session, a, 301, DURING_PRINT)
    attempt = uuid4()
    first = save(session, attempt, ResultPatch(lines=[Line(spool_id=a, after_weigh_in_g="6")]))
    line_id = first.lines[0].line_id
    assert balance(session, a)[0] == 94
    move = ResultPatch(patch=True, corrects=1, lines=[Line(line_id=line_id, spool_id=b)])
    moved = save(session, attempt, move)
    [line] = moved.lines
    assert line.grams is None and line.after_weigh_in_g == 6 and line.part_after_unknown
    report = spools.attempt_usage(session, attempt)
    assert report.total_is_minimum and report.total_g == 6
    assert balance(session, a) == (100, 0, 100)
    assert balance(session, b) == (94, 0, 0)
    finish = ResultPatch(patch=True, corrects=2, lines=[Line(line_id=line_id, grams="8")])
    done = save(session, attempt, finish)
    assert done.complete and balance(session, b) == (92, 0, 92)
    assert done.event_id
    spools.undo(session, OWNER, done.event_id)
    assert balance(session, b) == (94, 0, 0)


def test_unassigning_the_spool_keeps_the_minimum_on_the_print(session: Session) -> None:
    a = add_spool(session, "A", 100)
    b = add_spool(session, "B", 100)
    weigh(session, a, 301, DURING_PRINT)
    attempt = uuid4()
    first = save(session, attempt, ResultPatch(lines=[Line(spool_id=a, after_weigh_in_g="6")]))
    line_id = first.lines[0].line_id
    clear = Line(line_id=line_id, spool_id=None)
    save(session, attempt, ResultPatch(patch=True, corrects=1, lines=[clear]))
    report = spools.attempt_usage(session, attempt)
    assert report.total_is_minimum and report.total_g == 6
    assert balance(session, a)[0] == 100 and balance(session, b)[2] == 0
    assign = Line(line_id=line_id, spool_id=b)
    save(session, attempt, ResultPatch(patch=True, corrects=2, lines=[assign]))
    assert balance(session, b) == (94, 0, 0)


def test_tare_edit_restates_existing_gross_and_undo_restores_both_fields(
    client: TestClient, session: Session
) -> None:
    before = client.post(
        "/api/v1/spools", json={"reading": {"gross_g": "600", "tare_g": "200"}}
    ).json()
    spool = UUID(before["id"])
    url = f"/api/v1/spools/{spool}"
    assert before["net_g"] == "400"
    body = {"version": before["version"], "colour_name": "Black", "reading": {"tare_g": "601"}}
    refused = client.put(url, json=body)
    assert refused.status_code == 422 and refused.json()["code"] == "below_empty_weight"
    body["reading"] = {"tare_g": "220"}
    edited = client.put(url, json=body).json()
    assert edited["net_g"] == "380" and edited["saved_tare_g"] == "220"
    undone = spools.undo(session, OWNER, UUID(edited["event_id"]))
    assert stock_of(session, spool).colour_name is None and balance(session, spool)[0] == 400
    assert undone.event_id
    spools.undo(session, OWNER, undone.event_id)
    assert balance(session, spool)[0] == 380


def test_undo_restores_the_individual_empty_weight_of_each_reading(session: Session) -> None:
    spool = add_spool(session, "A", 400)
    newer = NewReading(gross_g=Decimal(600), tare_g=Decimal(210), measured_at=DURING_PRINT)
    spools.record_reading(session, OWNER, spool, newer)
    readings = select(WeighIn).where(WeighIn.spool_id == spool).order_by(WeighIn.measured_at)
    before = spools.get_spool(session, spool)
    assert [one.net_g for one in session.scalars(readings)] == [Decimal(400), Decimal(390)]
    event = spools.update_spool(
        session,
        OWNER,
        spool,
        before.description,
        version_read=before.version,
        reading=NewReading(tare_g=Decimal(220)),
    )
    assert event
    assert [one.net_g for one in session.scalars(readings)] == [Decimal(381), Decimal(380)]
    spools.undo(session, OWNER, event)
    assert [one.net_g for one in session.scalars(readings)] == [Decimal(400), Decimal(390)]


def test_channel_patch_does_not_transfer_a_split_to_an_earlier_weighing(session: Session) -> None:
    spool = add_spool(session, "A", 100)
    attempt = uuid4()
    weigh(session, spool, 301, STARTED_AT + timedelta(minutes=10))
    split = STARTED_AT + timedelta(minutes=15)
    reading = NewReading(gross_g=Decimal(299), measured_at=split)
    saved = spools.record_reading(session, OWNER, spool, reading)
    usage = Line(spool_id=spool, grams="6", after_weigh_in_g="4")
    first = save(session, attempt, ResultPatch(lines=[usage]))
    assert saved.event_id
    spools.undo(session, OWNER, saved.event_id)
    assert balance(session, spool)[2] == 94
    edit = Line(line_id=first.lines[0].line_id, channel=2)
    save(session, attempt, ResultPatch(patch=True, corrects=1, lines=[edit]))
    [active] = session.scalars(
        select(SettlementLine).where(SettlementLine.superseded_by_id.is_(None))
    )
    assert active.channel == 2 and active.split_at == split and active.after_weigh_in_g == 4
    assert balance(session, spool)[2] == 94


def test_separate_measured_steps_preserve_equal_amounts_and_undo_without_a_result(
    session: Session,
) -> None:
    scene = empty_scene(session)
    a, b = scene.add("A", 100), scene.add("B", 100)
    scene.load(1, "A")
    scene.load(2, "B")
    printed = scene.end(scene.start_print("Clip", 1, 2, started="10:00", seen="10:15"), "11:00")
    lines = [
        Line(spool_id=a, channel=1),
        Line(spool_id=b, channel=2),
        Line(grams="7"),
        Line(grams="7"),
    ]
    form = completion.QuickConfirmation(request=ResultPatch(lines=lines))
    completion.confirm(session, OWNER, printed, form, "four-lines")
    original = spools.attempt_usage(session, printed.id)
    ids = {line.line_id for line in original.lines}
    assert len(ids) == 4 and original.total_g == 14

    def apply(spool: UUID, gross: int, key: str) -> UUID:
        reading = NewReading(gross_g=Decimal(gross), measured_at=at("11:30"), retain_uncounted=True)
        saved = spools.record_reading(session, OWNER, spool, reading)
        assert saved.weigh_in_id
        offer = spools.measured_use(session, saved.weigh_in_id)
        assert offer
        request = ApplyWeighIn(attempt_id=printed.id, version=printed.version, basis=offer.basis)
        return completion.apply_weigh_in(session, OWNER, saved.weigh_in_id, request, key).event_id

    apply(a, 290, "first")
    assert spools.attempt_usage(session, printed.id).total_g == 24
    second = apply(b, 295, "second")
    assert spools.attempt_usage(session, printed.id).total_g == 29
    assert completion.undo_measured_use(session, OWNER, second)
    restored = spools.attempt_usage(session, printed.id)
    assert restored.total_g == 24 and {line.line_id for line in restored.lines} == ids
    assert printed.owner_result is None and printed.usage_confirmed
    assert (balance(session, a)[0], balance(session, b)[0]) == (90, 95)


@pytest.mark.parametrize("channel_known", [False, True])
def test_upgrading_a_mid_print_swap_preserves_legacy_free_and_reserved(
    session: Session, channel_known: bool
) -> None:
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory

    from filamentry.spools.free_filament_types import HeldAs, Hold, HoldPhase
    from filamentry.spools.print_contracts import PrintUse
    from tests.conftest import API_ROOT
    from tests.pushed_ledger import store_pushed_ledger
    from tests.test_spools_shelf_support import at as clock
    from tests.test_spools_shelf_support import (
        confirm,
        from_slot,
        load,
        over,
        running,
        shown,
        spool,
        tell,
    )

    scripts = ScriptDirectory.from_config(Config(str(API_ROOT / "alembic.ini")))
    revision = scripts.get_revision("0014_quick_ledger")
    assert revision is not None
    with Operations.context(MigrationContext.configure(session.connection())):
        revision.module.downgrade()
        a, b = spool(session, "Black A", 100), spool(session, "Black B", 100)
        load(session, a, 1, clock("17:30"))
        load(session, b, 1, clock("18:20"))
        report = over(running(from_slot(1, "24") if channel_known else PrintUse()))
        tell(session, report)
        if channel_known:
            confirm(session, report, used(a, 24), used(b, None))
        else:
            confirm(session, report, used(a, 24, channel=None))
        # Quick rules: "an update changes no shown amount". These are the holds
        # from 0c8fa100, including the separate protection for an unanswered amount.
        store_pushed_ledger(session)
        expected = (
            (
                Hold(
                    HeldAs.LINKED_ESTIMATE,
                    HoldPhase.GRAMS_UNKNOWN,
                    report.label,
                    Decimal(29),
                    Decimal(24),
                    print_id=report.attempt_id,
                    channel=1,
                ),
                Hold(
                    HeldAs.WHOLE_SPOOL,
                    HoldPhase.GRAMS_UNKNOWN,
                    report.label,
                    None,
                    print_id=report.attempt_id,
                ),
            )
            if channel_known
            else ()
        )
        entries = select(LedgerEntry.__table__).order_by(LedgerEntry.id)
        original = session.execute(entries).all()
        revision.module.upgrade()
        session.expire_all()
        assert session.execute(entries).all() == original
        stock = spools.free_filament(session, (a, b))
        assert stock[a].holds == ()
        assert stock[b].holds == expected
        assert shown(session, a) == (76, False, 0, 76, 76)
        assert shown(session, b) == (
            (100, True, 29, None, 0) if channel_known else (100, False, 0, 100, 100)
        )

        # A populated database also crosses every other revision in the join.
        chain = list(scripts.iterate_revisions("0020_page_read_indexes", "0013_trial_uploads"))
        for step in chain:
            step.module.downgrade()
        assert session.execute(entries).all() == original
        for step in reversed(chain):
            step.module.upgrade()
        session.expire_all()
        assert spools.free_filament(session, (a, b)) == stock
        assert session.execute(entries).all() == original
