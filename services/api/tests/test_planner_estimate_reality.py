"""Slicer and real use against PostgreSQL (D5, S15 and criteria 67–71)."""

from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import Base
from filamentry.core.settings import get_settings
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewRevision
from filamentry.main import create_app
from filamentry.planner import estimate_reality, plan_store
from filamentry.planner.estimate_reality import EstimateRealityView, read_comparison
from filamentry.printer import attempts, completion, matching, print_list
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState, OwnerResult
from filamentry.printer.fact_schemas import PrintOrder, PrintsPage
from filamentry.printer.models import Attempt
from filamentry.printer.saved_form import Confirmation, ContentResult
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from filamentry.spools.contracts import UsageLine
from tests.conftest import SavingClient
from tests.filament_scene import Scene, at, empty_scene
from tests.planner_scene import accepted_plan
from tests.test_planner_settings_support import history, saved, undo

pytestmark = pytest.mark.postgres
ADDRESS = "/api/v1/planner/estimate-reality"
BLACK = "Test bench black"
WHITE = "Test bench white"
SPARE_BLACK = "Test bench spare black"


def _clock(index: int, minute: int = 0) -> str:
    return (at("12:00") + timedelta(minutes=4 * index + minute)).strftime("%H:%M")


@dataclass(frozen=True)
class Bench:
    scene: Scene
    model_id: UUID
    revision_id: UUID
    plate_id: UUID

    @property
    def session(self) -> Session:
        return self.scene.session

    def start(self, index: int, *slots: int, plate: UUID | None = None) -> Attempt:
        print_row = self.scene.start_print(
            f"Test print {index}", *(slots or (1,)), started=_clock(index), seen=_clock(index, 2)
        )
        matching.apply_match(
            self.session,
            OWNER,
            print_row,
            plate_id=plate or self.plate_id,
            method=matching.BY_OWNER,
        )
        return print_row

    def line(
        self, grams: int | None, provenance: Provenance = Provenance.MANUAL, *, slot: int = 1
    ) -> UsageLine:
        spool = {1: BLACK, 2: WHITE, 3: SPARE_BLACK}[slot]
        return UsageLine(self.scene.spools[spool], slot, _grams(grams), provenance)

    def print(
        self, index: int, grams: int | None, provenance: Provenance = Provenance.MANUAL
    ) -> Attempt:
        print_row = self.start(index)
        self.scene.end(print_row, _clock(index, 2))
        _confirm(self.session, print_row, self.line(grams, provenance))
        return print_row


def _plate(
    session: Session,
    model_id: UUID,
    revision_id: UUID,
    *grams: int | None,
    provenance: Provenance = Provenance.SLICER,
) -> UUID:
    colours = ("Black", "White")
    return imports.create_plate(
        session,
        OWNER,
        NewPlate(
            model_id=model_id,
            name="Synthetic plate",
            contents=(PlateContent(revision_id, 2),),
            channels=tuple(
                ChannelRequirement(channel, "PETG", colour, None, _grams(amount))
                for channel, (colour, amount) in enumerate(zip(colours, grams, strict=False), 1)
            ),
            duration_s=120,
            provenance=provenance,
        ),
    )


def _grams(amount: int | None) -> Decimal | None:
    return None if amount is None else Decimal(amount)


@pytest.fixture
def bench(session: Session) -> Bench:
    scene = empty_scene(session)
    scene.add(BLACK, 5000, colour="Black")
    scene.add(WHITE, 5000, colour="White")
    scene.add(SPARE_BLACK, 5000, colour="Black")
    scene.load(1, BLACK)
    scene.load(2, WHITE)
    model = library.create_model(session, OWNER, NewModel("Test clips"))
    revision = library.add_revision(session, OWNER, NewRevision(model.part_id, "a"))
    plate = _plate(session, model.model_id, revision, 100)
    return Bench(scene, model.model_id, revision, plate)


def _confirm(
    session: Session,
    printed: Attempt,
    *lines: UsageLine,
    result: OwnerResult = OwnerResult.GOOD,
    contents: tuple[ContentResult, ...] = (),
) -> None:
    completion.confirm(
        session,
        OWNER,
        printed,
        Confirmation(
            result=result, lines=lines, contents=contents, corrects=printed.settlement_number
        ),
        str(uuid4()),
    )
    assert printed.usage_confirmed


def _get(client: TestClient) -> EstimateRealityView:
    response = client.get(ADDRESS)
    assert response.status_code == 200, response.text
    return EstimateRealityView.model_validate(response.json())


def _snapshot(session: Session) -> dict[str, list[tuple[Any, ...]]]:
    return {
        table.name: [
            tuple(row)
            for row in session.execute(select(table).order_by(*table.primary_key.columns))
        ]
        for table in Base.metadata.sorted_tables
    }


def _ids(view: EstimateRealityView) -> list[UUID]:
    return [row.attempt_id for row in view.prints]


def test_empty_database_returns_unknown_comparison_without_creating_defaults(
    session: Session, client: TestClient
) -> None:
    before = _snapshot(session)
    found = _get(client)

    assert found == read_comparison(session)
    assert found.prints == []
    assert found.difference_percent is None
    assert found.enough_count is None
    assert found.offered_percent is None
    assert not found.has_accepted_plan
    assert client.post(ADDRESS).status_code == 405
    assert _snapshot(session) == before


def test_suggests_from_saved_settings_and_keeps_stored_records(
    bench: Bench, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criteria 67 and 69. The 12 prints used 1,320 g against the slicer's 1,200 g."""
    for index in range(9):
        bench.print(index, 107)

    for index, used_g in enumerate((113, 114, 130), start=9):
        bench.print(index, used_g)

    session = bench.session
    accepted_plan(session, monkeypatch)
    session.commit()
    before = _snapshot(session)

    initial = _get(client)
    assert initial == read_comparison(session)
    assert initial.has_accepted_plan
    assert (initial.extra_percent, initial.fixed_g) == (Decimal(8), Decimal(3))
    assert (initial.difference_percent, initial.enough_count) == (10, 9)
    assert (initial.offered_percent, initial.offered_enough_count) == (11, 11)
    assert len(initial.prints) == 12
    assert _get(client) == initial
    assert _snapshot(session) == before

    current_plan = plan_store.accepted_plan(session)
    existing_changes = {
        entry["id"] for entry in history(client) if entry["action"] == "settings.changed"
    }
    saved_setting = saved(client, extra_percent="11")
    using_offer = _get(client)
    assert (using_offer.enough_count, using_offer.offered_percent) == (11, None)
    changes = {entry["id"] for entry in history(client) if entry["action"] == "settings.changed"}
    assert changes - existing_changes == {saved_setting["event_id"]}

    after_save = _snapshot(session)
    stored_print_data = (
        "imports_",
        "printer_attempt",
        "spools_ledger",
        "spools_settle",
        "spools_reserv",
        "spools_spools",
    )
    for table in before:
        if table.startswith(stored_print_data):
            assert after_save[table] == before[table], table

    assert plan_store.accepted_plan(session) == current_plan
    undo(client, saved_setting["event_id"])
    assert _get(client) == initial

    saved(client, extra_percent="15")
    with_too_much = _get(client)
    assert with_too_much.offered_percent == 11


def test_slicer_grams_never_count_and_fifth_weighed_print_enables_comparison(bench: Bench) -> None:
    """Criterion 68. The scale reading after each print shows exactly 100 g used."""
    session = bench.session
    weighed = []

    for index in range(5):
        printed = bench.start(index)
        bench.scene.end(printed, _clock(index, 2))
        gross_g = Decimal(5200 - 100 * (index + 1))
        spools.record_reading(
            session,
            OWNER,
            bench.scene.spools[BLACK],
            NewReading(gross_g=gross_g, measured_at=at(_clock(index, 3))),
        )
        weighed.append(printed)
        if index < 4:
            _confirm(session, printed, bench.line(100, Provenance.MEASURED))

    for index in range(5, 15):
        bench.print(index, 100, Provenance.SLICER)

    four = read_comparison(session)
    assert _ids(four) == [printed.id for printed in reversed(weighed[:4])]
    assert four.difference_percent is None
    assert four.offered_percent is None
    assert all(row.sources == ["measured"] and row.used_g == 100 for row in four.prints)

    _confirm(session, weighed[-1], bench.line(100, Provenance.MEASURED))
    five = read_comparison(session)
    assert _ids(five) == [printed.id for printed in reversed(weighed)]
    assert (five.difference_percent, five.enough_count, five.offered_percent) == (0, 5, None)


def test_wrong_results_demo_unconfirmed_and_incomplete_usage_are_excluded(bench: Bench) -> None:
    """Criterion 70, including a Good owner result after a failed printer report."""
    session = bench.session
    demo = bench.print(0, 106)
    demo.simulated = True
    assert read_comparison(session).prints == []

    eligible = bench.print(1, 0)
    unknown = bench.print(2, None)
    assert spools.attempt_usage(session, unknown.id).total_g is None
    bench.print(3, 100)

    unconfirmed = bench.start(4)
    bench.scene.end(unconfirmed, _clock(4, 2))

    for index, state in enumerate((AttemptState.FAILED, AttemptState.CANCELLED), start=5):
        printed = bench.start(index)
        bench.scene.end(printed, _clock(index, 2), state)
        _confirm(session, printed, bench.line(105))

    failed = bench.start(8)
    bench.scene.end(failed, _clock(8, 2))
    _confirm(session, failed, bench.line(109), result=OwnerResult.FAILED)

    partly_good = bench.start(9)
    bench.scene.end(partly_good, _clock(9, 2))
    _confirm(
        session,
        partly_good,
        bench.line(110),
        result=OwnerResult.PARTLY_GOOD,
        contents=(ContentResult(bench.revision_id, good=1, failed=1),),
    )

    newer = bench.print(11, 109)
    unknown_end = attempts.log(
        session,
        OWNER,
        NewAttempt(
            AttemptState.SUCCEEDED,
            plate_id=bench.plate_id,
            started_at=at(_clock(10)),
            form=Confirmation(result=OwnerResult.GOOD, lines=(bench.line(110),)),
        ),
    )
    assert unknown_end.usage_confirmed
    assert unknown_end.ended_after is None
    bench.start(12)

    found = read_comparison(session)
    assert _ids(found) == [newer.id, unknown_end.id, partly_good.id, eligible.id]
    assert found.prints[1].ended_at is None
    assert found.prints[1].used_g == Decimal(110)
    assert found.prints[3].used_g == Decimal(0)


@pytest.mark.parametrize("part_after_unknown", [False, True], ids=["at-least", "at-most"])
def test_usage_bounds_are_not_actual_amounts(bench: Bench, part_after_unknown: bool) -> None:
    printed = bench.start(0)
    bench.scene.end(printed, _clock(0, 2))
    spool = bench.scene.spools[BLACK]
    spools.record_reading(
        bench.session,
        OWNER,
        spool,
        NewReading(gross_g=Decimal(5100), measured_at=at(_clock(0, 1))),
    )
    line = UsageLine(
        spool,
        1,
        Decimal(109) if part_after_unknown else None,
        Provenance.MANUAL,
        after_weigh_in_g=None if part_after_unknown else Decimal(9),
        part_after_unknown=part_after_unknown,
    )
    _confirm(bench.session, printed, line)

    usage = spools.attempt_usage(bench.session, printed.id)
    assert usage.total_is_minimum == (not part_after_unknown)
    assert bench.scene.free(BLACK).is_upper_bound is part_after_unknown
    found = read_comparison(bench.session)
    assert found.prints == []
    assert found.difference_percent is None


def test_only_current_slicer_estimates_for_all_colours_count(bench: Bench) -> None:
    session = bench.session
    for index, (values, provenance) in enumerate(
        [((100,), Provenance.MANUAL), ((100, None), Provenance.SLICER)]
    ):
        plate = _plate(session, bench.model_id, bench.revision_id, *values, provenance=provenance)
        printed = bench.start(index, plate=plate)
        bench.scene.end(printed, _clock(index, 2))
        _confirm(session, printed, bench.line(104))

    old = bench.start(2)
    old.start_estimates = [{**one, "state": "old"} for one in old.start_estimates or []]
    bench.scene.end(old, _clock(2, 2))
    _confirm(session, old, bench.line(106))

    two_colours = _plate(session, bench.model_id, bench.revision_id, 100, 25)
    waste_missing = bench.start(3, 1, 2, plate=two_colours)
    waste_missing.start_estimates = [
        {**one, "waste_missing": True} for one in waste_missing.start_estimates or []
    ]
    bench.scene.end(waste_missing, _clock(3, 2))
    _confirm(session, waste_missing, bench.line(110), bench.line(24, slot=2))

    swapped = bench.start(4)
    bench.scene.load(1, SPARE_BLACK, _clock(4, 1))
    bench.scene.end(swapped, _clock(4, 2))
    _confirm(session, swapped, bench.line(60), replace(bench.line(45, slot=3), channel=1))
    bench.scene.load(1, BLACK, _clock(4, 3))

    good = bench.start(5, 1, 2, plate=two_colours)
    bench.scene.end(good, _clock(5, 2))
    _confirm(session, good, bench.line(100, Provenance.SLICER), bench.line(34, slot=2))
    assert read_comparison(session).prints == []

    _confirm(session, good, bench.line(101), bench.line(34, slot=2))
    [row] = read_comparison(session).prints
    assert row.attempt_id == good.id
    assert (row.estimate_g, row.used_g, row.short_g) == (Decimal(125), Decimal(135), Decimal(4))


def test_latest_twenty_are_ordered_by_end_and_allow_two_outliers(bench: Bench) -> None:
    prints = {}
    for index in reversed(range(22)):
        prints[index] = bench.print(index, 160 if index in (20, 21) else 110).id

    found = read_comparison(bench.session)
    assert _ids(found) == [prints[index] for index in reversed(range(2, 22))]
    assert found.enough_count == 18
    assert found.offered_percent is None
    assert not found.exceeds_limit


def test_route_uses_one_snapshot_when_a_print_is_confirmed_between_pages(
    bench: Bench,
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    older_ids = [bench.print(index, 107).id for index in range(4)]
    pending = bench.start(4)
    bench.scene.end(pending, _clock(4, 2))
    pending_id = pending.id
    bench.session.commit()
    line = bench.line(107)
    read_page = print_list.prints_page

    def page_then_confirm(
        session: Session,
        wanted: print_list.PrintFilter,
        order: PrintOrder,
        *,
        limit: int,
        offset: int,
    ) -> PrintsPage:
        page = read_page(session, wanted, order, limit=limit, offset=offset)
        if offset == 0:
            with session_factory.begin() as writer:
                _confirm(writer, writer.get_one(Attempt, pending_id), line)

        return page

    with monkeypatch.context() as patch:
        patch.setattr(estimate_reality, "_PAGE_SIZE", 2)
        patch.setattr(print_list, "prints_page", page_then_confirm)
        before_confirmation = _get(client)

    assert _ids(before_confirmation) == older_ids[::-1]
    assert before_confirmation.difference_percent is None

    after_confirmation = _get(client)
    assert _ids(after_confirmation) == [pending_id, *older_ids[::-1]]
    assert after_confirmation.difference_percent == 7


def test_equal_estimates_do_not_make_two_spools_of_one_colour_count_as_two_colours(
    bench: Bench,
) -> None:
    session = bench.session
    plate = _plate(session, bench.model_id, bench.revision_id, 100, 100)
    same_colour = attempts.log(
        session,
        OWNER,
        NewAttempt(
            AttemptState.SUCCEEDED,
            plate_id=plate,
            started_at=at(_clock(0)),
            ended_at=at(_clock(0, 2)),
            form=Confirmation(
                result=OwnerResult.GOOD,
                lines=(bench.line(105), bench.line(109, slot=3)),
            ),
        ),
    )
    usage = spools.attempt_usage(session, same_colour.id)
    assert same_colour.printer_id is None
    assert usage.complete
    assert [line.estimate_g for line in usage.lines] == [Decimal(100), Decimal(100)]

    both_colours = bench.start(1, 1, 2, plate=plate)
    bench.scene.end(both_colours, _clock(1, 2))
    _confirm(session, both_colours, bench.line(105), bench.line(109, slot=2))

    [row] = read_comparison(session).prints
    assert row.attempt_id == both_colours.id
    assert row.estimate_g == Decimal(200)
    assert row.used_g == Decimal(214)


def test_one_outlier_does_not_decide_and_two_can_exceed_the_limit(bench: Bench) -> None:
    """Criterion 71. A correction first gives an offer, then pushes it over the limit."""
    prints = [bench.print(index, amount) for index, amount in enumerate((107, 107, 107, 107, 140))]
    corrected = prints[3]

    initial = read_comparison(bench.session)
    assert initial.enough_count == 4
    assert initial.offered_percent is None
    assert not initial.exceeds_limit

    _confirm(bench.session, corrected, bench.line(114))
    with_offer = read_comparison(bench.session)
    assert (with_offer.enough_count, with_offer.offered_percent) == (3, 11)

    _confirm(bench.session, corrected, bench.line(160))
    _confirm(bench.session, prints[4], bench.line(160))
    over_limit = read_comparison(bench.session)
    assert over_limit.exceeds_limit
    assert over_limit.difference_percent is None
    assert over_limit.offered_percent is None
    assert len(over_limit.prints) == 5


def test_new_estimate_does_not_replace_start_figures_and_removal_can_be_undone(
    bench: Bench, client: TestClient
) -> None:
    session = bench.session
    printed = attempts.log(
        session,
        OWNER,
        NewAttempt(
            AttemptState.SUCCEEDED,
            plate_id=bench.plate_id,
            started_at=at(_clock(0)),
            ended_at=at(_clock(0, 2)),
            form=Confirmation(result=OwnerResult.GOOD, lines=(bench.line(110),)),
        ),
        str(uuid4()),
    )
    attempt_id = printed.id
    session.commit()
    [at_start] = _get(client).prints
    assert (at_start.estimate_g, at_start.used_g) == (Decimal(100), Decimal(110))

    imports.set_manual_estimate(
        session,
        OWNER,
        bench.plate_id,
        channels=(ChannelRequirement(1, "PETG", "Black", None, Decimal(150)),),
        total_grams=Decimal(150),
        duration_s=120,
    )
    session.commit()
    assert _get(client).prints == [at_start]

    address = f"/api/v1/printer/attempts/{attempt_id}"
    fresh = client.get(address).json()
    removed = client.post(f"{address}/remove", json={"version": fresh["version"]})
    assert removed.status_code == 200, removed.text
    assert _get(client).prints == []

    restored = client.post(f"{address}/put-back", json={"version": removed.json()["version"]})
    assert restored.status_code == 200, restored.text
    assert _get(client).prints == [at_start]


def test_another_owner_device_with_a_revoked_session_is_refused(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", "synthetic-setup-code")
    get_settings.cache_clear()
    base_url = "https://testserver"
    headers = {"Origin": base_url}
    with (
        SavingClient(create_app(), base_url=base_url, headers=headers) as owner,
        SavingClient(create_app(), base_url=base_url, headers=headers) as other,
    ):
        setup = owner.post(
            "/api/v1/auth/setup",
            json={"setup_token": "synthetic-setup-code", "password": "synthetic-password"},
        )
        assert setup.status_code == 200, setup.text
        other_login = other.post("/api/v1/auth/sign-in", json={"password": "synthetic-password"})
        assert other_login.status_code == 200, other_login.text

        assert owner.get(ADDRESS).status_code == 200
        assert other.get(ADDRESS).status_code == 200

        stale_cookies = dict(other.cookies)
        other.headers["X-CSRF-Token"] = other_login.json()["csrf_token"]
        assert other.post("/api/v1/auth/sign-out").status_code == 200
        other.cookies.update(stale_cookies)

        refused = other.get(ADDRESS)
        assert refused.status_code == 401, refused.text
        assert owner.get(ADDRESS).status_code == 200
