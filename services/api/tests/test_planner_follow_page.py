"""The planner page while the accepted plan runs (docs/design/D5.md, "While the plan runs")."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.signals import Provenance
from filamentry.demo.data import at
from filamentry.demo.spool_data import SPOOLS
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.library.contracts import NewRevision
from filamentry.planner import plan_store
from filamentry.planner import service as planner
from filamentry.planner.contracts import DateKind, DateValues
from filamentry.planner.follow import panels
from filamentry.planner.follow.facts import read_plan_now
from filamentry.planner.follow.forecast import calendar_of, forecast_of
from filamentry.planner.follow.missed import late_start
from filamentry.planner.follow.page import read_page
from filamentry.planner.follow.plates import list_plates
from filamentry.planner.follow.risk import read_risk
from filamentry.planner.models import RunRow
from filamentry.planner.plan_contracts import (
    DraftKind,
    LeftOut,
    LeftOutBy,
    PlanLeftOutReason,
    PlanLine,
    PlanRun,
    RowStatus,
)
from filamentry.planner.plan_models import PlanRow
from filamentry.planner.schemas_draft import PinChange, field_of
from filamentry.planner.schemas_follow import (
    HeadlineCode,
    PageView,
    PanelCode,
    PlannerPageState,
    PlannerPlateFilter,
    PlateSort,
    PlatesView,
)
from filamentry.printer import completion, filament_use
from filamentry.printer import service as printer
from filamentry.printer.attempts import NewAttempt, get_attempt, log
from filamentry.printer.contracts import AttemptState, OwnerResult
from filamentry.printer.saved_form import Confirmation
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from filamentry.spools.contracts import UsageLine
from tests.filament_scene import follow
from tests.planner_scene import (
    PLANNED,
    PlannerScene,
    accepted_plan,
    grams_of,
    label_prints,
    open_project,
    plate_06_failed,
    saturday_evening,
    times_of,
)

pytestmark = pytest.mark.postgres


def plates(
    session: Session, chosen: PlannerPlateFilter = PlannerPlateFilter.ALL, search: str = ""
) -> PlatesView:
    return list_plates(
        session, search=search, chosen=chosen, sort=PlateSort.PLAN, limit=24, offset=0
    )


def statuses(session: Session) -> dict[str | None, RowStatus]:
    return {row.plate.number: row.status for row in plates(session).items}


def panel_code(page: PageView) -> PanelCode | None:
    return None if page.panel is None else page.panel.code


def saturday_with_named_spools(scene: PlannerScene) -> None:
    """As ``saturday_evening``, but the owner said which spool Frame prints from."""
    for number in ("01", "02", "10"):
        scene.finish(number)

    scene.set_clock("2026-01-16 22:00")
    scene.start("04")
    scene.set_clock("2026-01-17 19:00")
    scene.start("03")


def accept_again(scene: PlannerScene, *runs: PlanRun, **settings: Any) -> None:
    """The same plan with other or more plates in it, or made with other settings, without
    reserving anything more."""
    current = plan_store.accepted_plan(scene.session)
    assert current is not None
    changed = {run.run_id: run for run in runs}
    kept = [changed.pop(run.run_id, run) for run in current.runs]
    now = printer.source_state(scene.session).now
    made_with = replace(current.made_with, settings=replace(current.made_with.settings, **settings))
    plan_store.lock_planner(scene.session)
    plan_id = plan_store.store_proposal(
        scene.session,
        replace(current, runs=(*kept, *changed.values()), made_with=made_with),
        now,
    )
    plan_store.mark_accepted(scene.session, plan_id, now)
    scene.plan_id = plan_id


def with_nut_holder_left_out(scene: PlannerScene) -> None:
    scene.add_plates("12")
    accept_again(
        scene,
        PlanRun(
            run_id=scene.runs["12"],
            plate_id=scene.plates["12"],
            project_id=scene.project_id,
            copy_number=1,
            try_number=1,
            is_demo=True,
            place=None,
            left_out=LeftOut(
                LeftOutBy.PLANNER,
                PlanLeftOutReason.TOO_LITTLE_FILAMENT,
                channel=1,
                spool_id=scene.spools["White"],
                needed_g=Decimal(35),
                short_g=Decimal(16),
                at_least=True,
            ),
        ),
    )


# --- States ---------------------------------------------------------------------------------------


def test_without_projects_or_a_plan_the_page_says_so(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = read_page(session)
    open_project(session, monkeypatch)
    waiting = read_page(session)

    assert (empty.state, empty.headline, empty.panel) == (PlannerPageState.FIRST_USE, None, None)
    assert (waiting.state, waiting.headline) == (PlannerPageState.NOTHING_PLANNED, None)


def test_the_accepted_plan_says_when_to_be_back(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 17:50")
    page = read_page(session)

    assert page.state is PlannerPageState.PLAN
    assert page.title == "NAS enclosure"
    assert page.headline is not None
    assert page.headline.code is HeadlineCode.BE_BACK_TODAY
    assert times_of(page.headline.at) == "Thu 18:00"
    assert page.headline.starts is not None
    assert page.headline.starts.number == "01"
    assert len(page.days) == 5
    assert len(page.visits) == 7
    # The first visit starts 01 and 02, and the last one only takes 09 off.
    assert [step.starts and step.starts.number for step in page.visits[0].steps] == ["01", "02"]
    assert page.visits[-1].steps[-1].takes_off is not None
    assert page.visits[-1].steps[-1].takes_off.number == "09"
    assert page.visits[-1].steps[-1].starts is None


def test_on_saturday_evening_the_page_shows_what_is_real(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 25."""
    saturday_evening(session, monkeypatch)
    page = read_page(session)
    shown = statuses(session)

    assert {number for number, status in shown.items() if status is RowStatus.FINISHED} == {
        "01",
        "02",
        "10",
    }
    assert shown["04"] is RowStatus.TO_CONFIRM
    assert shown["03"] is RowStatus.PRINTING
    assert page.running is not None
    assert times_of(page.running.ends_at) == "Sat 20:57"
    assert page.to_confirm is not None
    assert page.to_confirm.free_after_g == 52

    assert page.totals is not None
    assert page.totals.print_s == pytest.approx((36 * 60 + 20) * 60, abs=60)
    assert page.totals.swap_s == 90 * 60
    assert page.totals.waiting_s == pytest.approx(59 * 60, abs=60)
    [white] = [one for one in page.spools if one.spool.label == "White"]
    assert white.reserved_g == 510


def test_nothing_is_stored_by_reading_the_page_twice(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    saturday_evening(session, monkeypatch)
    session.commit()

    first = client.get("/api/v1/planner/page")
    second = client.get("/api/v1/planner/page")

    assert first.status_code == 200
    assert first.json() == second.json()
    assert client.get("/api/v1/planner/plates?filter=to_confirm").json()["total"] == 1


# --- Filament -------------------------------------------------------------------------------------


def test_a_plate_that_was_left_out_shows_what_it_misses_now(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criteria 4, 25 and 28: 16 g on Thursday, 9 g on Saturday, and room once 04 is confirmed."""
    scene = accepted_plan(session, monkeypatch)
    with_nut_holder_left_out(scene)
    [thursday] = plates(session, PlannerPlateFilter.LEFT_OUT).items

    scene.set_clock("2026-01-17 19:00")

    saturday_with_named_spools(scene)
    [saturday] = plates(session, PlannerPlateFilter.LEFT_OUT).items
    before = panel_code(read_page(session))
    confirm(scene, "04")
    after = read_page(session)

    assert thursday.status is RowStatus.TOO_LITTLE_FILAMENT
    assert thursday.left_out is not None
    assert thursday.left_out.short_g == 16
    assert saturday.left_out is not None
    assert saturday.left_out.short_g == 9
    assert before is not PanelCode.ROOM_IN_PLAN
    assert panel_code(after) is PanelCode.ROOM_IN_PLAN


def confirm(scene: PlannerScene, number: str, *, knows_grams: bool = True) -> None:
    """With the slicer's grams, or with "Don't know yet"."""

    [found] = printer.attempts_for_runs(scene.session, [scene.runs[number]])
    spool = next(spool for one, spool, *_ in PLANNED if one == number)
    grams = grams_of(number) if knows_grams else None
    line = UsageLine(scene.spools[spool], 1, grams, Provenance.MANUAL)
    completion.confirm(
        scene.session,
        OWNER,
        get_attempt(scene.session, found.attempt_id, lock=True),
        Confirmation(result=OwnerResult.GOOD, lines=(line,)),
        str(uuid4()),
    )
    scene.session.flush()


def weigh(scene: PlannerScene, spool: str, net_g: str) -> None:
    now = printer.source_state(scene.session).now
    [tare_g] = [one.tare_g for one in SPOOLS if one.label == spool]
    assert tare_g is not None
    spools.record_reading(
        scene.session,
        OWNER,
        scene.spools[spool],
        NewReading(gross_g=Decimal(net_g) + tare_g, tare_g=tare_g, measured_at=now),
    )
    scene.session.flush()


def test_a_weighing_that_leaves_too_little_asks_and_one_that_doesnt_is_silent(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 16 before the calculation: 162 g is reserved on Black C."""
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 17:45")
    weigh(scene, "Black C", "170")
    silent = read_page(session)
    scene.set_clock("2026-01-15 17:50")
    weigh(scene, "Black C", "160")
    short = read_page(session)

    assert panel_code(silent) is None
    assert short.panel is not None
    assert short.panel.code is PanelCode.CHANGE_AFTER_WEIGHING
    assert short.panel.title == "Black C is 2 g short"
    assert [plate.number for plate in short.panel.plates] == ["10"]
    [enough] = [spool for spool in silent.spools if spool.spool.label == "Black C"]
    [too_short] = [spool for spool in short.spools if spool.spool.label == "Black C"]
    assert enough.left_after_g is not None
    assert too_short.left_after_g is None


@pytest.mark.parametrize("knows_grams", [True, False])
def test_free_after_confirming_is_only_told_when_no_other_print_holds_the_spool(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch, knows_grams: bool
) -> None:
    """Criterion 54: with "Don't know yet" for Frame, White stays held."""
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-17 19:00")
    saturday_with_named_spools(scene)
    confirm(scene, "04", knows_grams=knows_grams)
    scene.set_clock("2026-01-17 21:00")
    page = read_page(session)
    new_plates_g = scene.amounts("White")[2]

    assert page.to_confirm is not None and page.to_confirm.plate is not None
    assert page.to_confirm.plate.number == "03"
    assert (page.to_confirm.free_after_g is not None) == knows_grams
    assert (new_plates_g == 0) != knows_grams


def test_keep_my_plan_silences_one_weighing_and_the_row_says_what_is_short(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 17:45")
    weigh(scene, "Black C", "160")
    session.commit()
    url = f"/api/v1/planner/spools/{scene.spools['Black C']}/keep-plan"
    asked = read_page(session).panel
    assert asked is not None and asked.code is PanelCode.CHANGE_AFTER_WEIGHING
    body = {"weighed_at": asked.facts["weighed_at"]}

    other_weighing = client.post(url, json={"weighed_at": "2026-01-15T10:00:00Z"})
    other_spool = client.post(
        url.replace(str(scene.spools["Black C"]), str(scene.spools["White"])), json=body
    )
    kept = [client.post(url, json=body).status_code for _ in range(2)]
    session.expire_all()
    silent = read_page(session)
    [row] = [one for one in plates(session).items if one.plate.number == "10"]

    scene.set_clock("2026-01-15 17:50")
    weigh(scene, "Black C", "159")
    session.commit()
    again = read_page(session).panel

    assert (other_weighing.status_code, other_weighing.json()["code"]) == (409, "another_weighing")
    assert other_spool.status_code == 409
    assert kept == [200, 200]
    assert panel_code(silent) is None
    assert row.status is RowStatus.TOO_LITTLE_FILAMENT
    assert row.short is not None and row.left_out is None
    assert (row.short.spool.label, row.short.short_g) == ("Black C", Decimal(2))
    assert again is not None and again.code is PanelCode.CHANGE_AFTER_WEIGHING
    assert again.title == "Black C is 3 g short"


def test_a_print_outside_the_plan_without_an_end_leaves_no_clock_times(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    label_prints(session, monkeypatch)
    page = read_page(session)

    assert panel_code(page) is PanelCode.END_UNKNOWN
    assert page.headline is not None
    assert page.headline.code is HeadlineCode.NO_CLOCK_TIMES
    assert page.totals is not None
    assert page.totals.waiting_s is None
    assert page.to_weigh is not None
    assert [one.label for one in page.to_weigh.spools] == ["Black A", "White"]


@pytest.mark.parametrize("newer_print", [None, "demo", "own"])
def test_headline_names_an_ended_print_outside_the_plan(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch, newer_print: str | None
) -> None:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 18:16")
    attempt = scene.start_label()
    scene.set_clock("2026-01-15 18:40")
    attempt.state = AttemptState.SUCCEEDED
    attempt.ended_after = attempt.ended_by = at("2026-01-15 18:40")
    session.flush()
    filament_use.report(session, attempt)

    if newer_print is not None:
        scene.set_clock("2026-01-15 19:00")
        is_demo = newer_print == "demo"
        line = (
            UsageLine(scene.spools["Black C"], 3, Decimal(6), Provenance.MANUAL)
            if is_demo
            else UsageLine(None, None, Decimal(0), Provenance.MANUAL)
        )
        newer = log(
            session,
            OWNER,
            NewAttempt(
                AttemptState.SUCCEEDED,
                name="Another clip",
                revision_id=scene.label_revision_id if is_demo else None,
                started_at=at("2026-01-15 18:41"),
                ended_at=at("2026-01-15 19:00"),
                form=Confirmation(result=OwnerResult.GOOD, lines=(line,)),
            ),
        )
        assert newer.planned_run_id is None and newer.usage_confirmed
        assert not is_demo or newer.settlement_complete

    page = read_page(session)

    assert page.running is None
    assert page.headline is not None
    assert page.headline.takes_off is None
    assert page.headline.takes_off_name == (None if newer_print == "demo" else "Two-tone label")


def test_a_risky_plate_is_named_until_the_owner_keeps_the_plan(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-18 22:39")

    for number in ("01", "02", "10", "04", "03", "11", "05", "07", "08"):
        scene.finish(number)

    page = read_page(session)
    risk = read_risk(session, None)
    session.commit()
    assert client.post(f"/api/v1/planner/runs/{scene.runs['06']}/keep-risk").status_code == 200
    kept = read_page(session)

    assert page.headline is not None
    assert page.headline.risky_plate is not None
    assert page.headline.risky_plate.number == "06"
    assert risk.plate is not None
    assert [one.short_g for one in risk.shortages] != []
    assert kept.headline is not None
    assert kept.headline.risky_plate is None
    assert read_risk(session, None).is_kept


def test_a_failed_plate_stays_in_its_row(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 12: nine finished plates don't move."""
    plate_06_failed(session, monkeypatch)
    shown = statuses(session)

    assert shown["06"] is RowStatus.FAILED
    assert shown["09"] is RowStatus.PLANNED
    assert list(shown).index("06") == 9


# --- Rules, dates and visits ----------------------------------------------------------------------


def test_days_away_that_the_plan_needs_are_told_and_never_move_it(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    accepted_plan(session, monkeypatch)
    before = read_page(session)
    day = at("2026-01-17").date()
    monkeypatch.setattr("filamentry.planner.stored_dates.today", lambda _: at("2026-01-15").date())
    planner.add_dates(session, OWNER, DateValues(DateKind.AWAY, day, "00:00", day, "24:00"))
    page = read_page(session)

    assert page.panel is not None
    assert page.panel.code is PanelCode.AWAY
    assert times_of(page.panel.planned_at) == "Sat 18:08"
    assert before.totals is not None and page.totals is not None
    assert page.totals.last_print_ends_at == before.totals.last_print_ends_at


def test_a_missed_visit_shows_the_old_and_the_new_end(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 31."""
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-17 19:00")
    saturday_with_named_spools(scene)
    scene.set_clock("2026-01-17 21:30")
    still_there = read_page(session)
    scene.set_clock("2026-01-18 09:05")
    page = read_page(session)

    assert panel_code(still_there) is PanelCode.LATER_THAN_PLANNED
    assert page.panel is not None
    assert page.panel.code is PanelCode.VISIT_MISSED
    assert times_of(page.panel.planned_at) == "Sat 21:12"
    assert times_of(page.panel.ends_before_at) == "Mon 09:49"
    assert times_of(page.panel.ends_now_at) == "Tue 09:49"

    session.commit()
    url = f"/api/v1/planner/visits/{scene.runs['11']}/missed"
    assert page.panel.planned_at is not None
    body = {"planned_at": page.panel.planned_at.isoformat(), "answer": "seen"}
    another = {"planned_at": "2026-01-17T10:00:00Z", "answer": "seen"}
    assert client.post(url, json=another).status_code == 409
    assert client.post(url, json=body).status_code == 204
    assert client.post(url, json=body).status_code == 204
    session.expire_all()
    assert panel_code(read_page(session)) is not PanelCode.VISIT_MISSED


def plate_02_waits_for_the_morning(scene: PlannerScene, *, duration_s: int) -> None:
    """No printing overnight. 01 ended Thu 21:55, and the plan has 02 on Fri 07:15."""
    current = plan_store.accepted_plan(scene.session)
    assert current is not None
    starts_at = at("2026-01-16 07:15")
    waits = replace(
        current.runs[1],
        starts_at=starts_at,
        ends_at=starts_at + timedelta(seconds=duration_s),
        duration_s=duration_s,
    )
    accept_again(scene, waits, prints_may_run_overnight=False)
    scene.set_clock("2026-01-15 21:56")
    scene.finish("01")


@pytest.mark.parametrize("is_connected", [True, False])
def test_a_plate_that_waits_for_the_morning_is_late_only_after_that(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch, is_connected: bool
) -> None:
    scene = accepted_plan(session, monkeypatch)
    plate_02_waits_for_the_morning(scene, duration_s=5 * 3600)
    monkeypatch.setattr(panels, "is_connected", lambda _: is_connected)
    on_time = []

    # Just after the print before it, once the hours of that evening are over, and that morning.
    for moment in ("2026-01-15 22:00", "2026-01-15 23:30", "2026-01-16 07:00"):
        scene.set_clock(moment)
        on_time.append(panel_code(read_page(session)))

    scene.set_clock("2026-01-16 07:30")
    late = read_page(session).panel
    scene.set_clock("2026-01-16 09:00")
    missed = read_page(session).panel

    assert on_time == [None if is_connected else PanelCode.NOT_CONNECTED] * 3
    assert late is not None and missed is not None

    if is_connected:
        assert late.title.endswith("starts 30 min late")

    assert missed.code is (PanelCode.VISIT_MISSED if is_connected else PanelCode.DID_IT_START)
    assert times_of(missed.planned_at) == "Fri 07:15"


def test_a_visit_is_missed_when_the_print_no_longer_ends_before_the_night(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At 22:20 there is time for a swap, and not for the 30 min of the print."""
    scene = accepted_plan(session, monkeypatch)
    plate_02_waits_for_the_morning(scene, duration_s=30 * 60)
    current = plan_store.accepted_plan(session)
    assert current is not None
    accept_again(
        scene,
        replace(current.runs[1], starts_at=at("2026-01-15 22:11")),
        prints_may_run_overnight=False,
    )
    scene.set_clock("2026-01-15 22:20")
    now = read_plan_now(session)
    assert now is not None
    late = late_start(now, forecast_of(now), calendar_of(now))

    assert late is not None and late.is_missed
    assert times_of(late.run.starts_at) == "Fri 07:15"


def test_a_plate_whose_part_has_a_new_version_keeps_its_place_and_makes_times_tentative(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criteria 63 and 64, for K24.20."""
    scene = accepted_plan(session, monkeypatch)
    before = read_page(session)
    row = plates(session).items[0]
    assert before.visits[0].is_tentative is False
    plate = next(iter(scene.plates.values()))

    revision_id = imports.plate_requirements(session, [plate])[plate].contents[0].revision_id
    part_id = library.revision_refs(session, [revision_id])[revision_id].part_id
    library.add_revision(session, OWNER, NewRevision(part_id, "2", use_now=True))
    page = read_page(session)
    shown = plates(session).items

    assert row.status is RowStatus.PLANNED
    assert panel_code(page) is PanelCode.NEW_REVISION
    assert shown[0].status is RowStatus.NEEDS_NEW_SLICE
    assert shown[0].lines[0].reserved_g == 27
    # Its start stays firm, and everything after it says "about".
    assert (shown[0].times.start_is_tentative, shown[0].times.end_is_tentative) == (False, True)
    assert all(one.times.start_is_tentative for one in shown[1:])
    assert [one.place for one in shown] == list(range(1, 12))


# --- The repeat after a fit check -----------------------------------------------------------------


def with_a_repeat(scene: PlannerScene, *, duration_s: int | None) -> None:
    """01 didn't fit. Its second try starts Friday 18:15 at the earliest, with the old figures."""
    repeat = RunRow(
        project_id=scene.project_id,
        plate_id=scene.plates["01"],
        copy_number=1,
        try_number=2,
        retry_of_id=scene.runs["01"],
        is_demo=True,
    )
    scene.session.add(repeat)
    scene.session.flush()
    current = plan_store.accepted_plan(scene.session)
    assert current is not None
    first = current.runs[0]
    line = first.lines[0]
    second_try = replace(
        first,
        run_id=repeat.id,
        try_number=2,
        place=3,
        is_placeholder=True,
        duration_s=duration_s,
        starts_at=None if duration_s is None else at("2026-01-16 18:15"),
        ends_at=None,
        off_bed_at=None,
        lines=(
            PlanLine(1, line.spool_id, 1, None, line.estimate_g, line.reserved_g)
            if duration_s is not None
            else PlanLine(1, line.spool_id, 1, None, None, None),
        ),
    )
    # 05 prints on Friday during the day, before the repeat.
    by_number = {number: run for (number, *_), run in zip(PLANNED, current.runs, strict=True)}
    order = ("01", "02", None, "05", "10", "04", "03", "11", "07", "08", "06", "09")
    runs = [
        replace(second_try if number is None else by_number[number], place=place)
        for place, number in enumerate(order, start=1)
    ]
    now = printer.source_state(scene.session).now
    plan_store.lock_planner(scene.session)
    plan_id = plan_store.store_proposal(scene.session, replace(current, runs=tuple(runs)), now)
    plan_store.mark_accepted(scene.session, plan_id, now)
    scene.runs["01 again"] = repeat.id


def test_the_times_after_a_repeat_are_tentative_and_it_cant_be_the_next_one(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 11: the repeat waits for its new slice."""
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-16 07:05")
    scene.finish("01")
    scene.finish("02")
    with_a_repeat(scene, duration_s=7791)
    rows = plates(session).items
    names = [(row.plate.number, row.plate.try_number) for row in rows[:4]]
    [repeat] = [row for row in rows if row.plate.try_number == 2]

    # 05 doesn't wait for it, so it goes first.
    assert names == [("01", 1), ("02", 1), ("05", 1), ("01", 2)]
    assert repeat.status is RowStatus.WAITS_FOR_SLICE
    assert repeat.is_placeholder
    assert times_of(repeat.times.starts_at) is not None
    assert (repeat.times.start_is_tentative, repeat.times.end_is_tentative) == (False, True)
    assert all(row.times.start_is_tentative for row in rows[4:])
    session.commit()
    refused = client.post(
        f"/api/v1/planner/runs/{scene.runs['01 again']}/started",
        json={
            "started_at": "2026-01-16T06:04:00Z",
            "spools": [{"channel": 1, "spool_id": str(scene.spools["Black A"])}],
        },
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "waits_for_slice")


def test_a_repeat_without_an_old_estimate_has_no_times_and_no_end(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 55."""
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-16 07:05")
    scene.finish("01")
    scene.finish("02")
    with_a_repeat(scene, duration_s=None)
    page = read_page(session)
    [repeat] = [row for row in plates(session).items if row.plate.try_number == 2]

    assert panel_code(page) is PanelCode.NO_OLD_ESTIMATE
    assert repeat.times.starts_at is None
    assert repeat.times.ends_at is None
    assert page.totals is not None
    assert page.totals.last_print_ends_at is None
    # What doesn't wait for it is planned as usual.
    assert page.headline is not None
    assert page.headline.starts is not None
    assert page.headline.starts.number == "05"


# --- The list, and another source -----------------------------------------------------------------


def test_the_plates_are_found_by_number_and_name_and_counted_over_the_whole_plan(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    saturday_evening(session, monkeypatch)
    found = plates(session, search="06")
    longest = list_plates(
        session,
        search="",
        chosen=PlannerPlateFilter.TO_PRINT,
        sort=PlateSort.LONGEST,
        limit=2,
        offset=0,
    )

    assert [row.plate.number for row in found.items] == ["06"]
    assert found.counts[PlannerPlateFilter.ALL] == 11
    assert found.counts[PlannerPlateFilter.TO_PRINT] == 6
    assert (longest.total, len(longest.items)) == (6, 2)
    durations = [row.duration_s or 0 for row in longest.items]
    assert durations == sorted(durations, reverse=True)


def test_a_sample_plan_beside_another_source_asks_nothing(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    accepted_plan(session, monkeypatch)
    follow(monkeypatch, is_demo=False)
    page = read_page(session)

    assert (page.is_demo, page.headline, page.panel) == (True, None, None)
    assert utc_now() - page.now < timedelta(minutes=1)
    assert page.totals is not None
    assert times_of(page.totals.last_print_ends_at) == "Mon 09:49"


def test_a_pin_shows_until_the_plan_has_it_without_a_place(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    pins = [
        PinChange(kind=DraftKind.PIN, run_id=scene.runs["10"], place=3),
        PinChange(kind=DraftKind.PIN, run_id=scene.runs["04"], place=None),
    ]
    session.get_one(PlanRow, scene.plan_id).draft = {
        field_of(pin): pin.model_dump(mode="json") for pin in pins
    }
    session.flush()

    assert [row.plate.number for row in plates(session).items if row.is_pinned] == ["10"]
