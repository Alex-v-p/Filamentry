"""What printer, imports and filament hear about the accepted plan (``core/plan_port.py``)."""

from datetime import timedelta
from decimal import ROUND_FLOOR, Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.plan_port import ResultMeant, plan
from filamentry.demo.data import at
from filamentry.imports import service as imports
from filamentry.planner import plan_store
from filamentry.planner.port import PlannerPort
from filamentry.planner.removing import remove_plan
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from tests.filament_scene import follow
from tests.planner_scene import (
    PlannerScene,
    accepted_plan,
    label_prints,
    open_project,
    plate_06_failed,
    reserve_of,
    saturday_evening,
    times_of,
)

pytestmark = pytest.mark.postgres

API = "/api/v1"


@pytest.fixture
def port(client: TestClient) -> PlannerPort:
    """``client`` loads the modules, which connect the planner."""
    connected = plan()
    assert isinstance(connected, PlannerPort)

    return connected


def meant(scene: PlannerScene, attempt: Attempt, number: str, *spools_used: str) -> ResultMeant:
    return ResultMeant(
        attempt_id=attempt.id,
        planned_run_id=scene.runs[number],
        good_pieces=None,
        used_g={scene.spools[name]: None for name in spools_used},
    )


def weigh(scene: PlannerScene, spool: str, net_g: str) -> None:
    spools.record_reading(
        scene.session, OWNER, scene.spools[spool], NewReading(rough_net_g=Decimal(net_g))
    )
    scene.session.flush()


# --- Planned prints -------------------------------------------------------------------------------


def test_without_an_accepted_plan_nothing_is_planned(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = open_project(session, monkeypatch)

    assert port.next_planned(session) is None
    assert port.planned_plates(session, scene.plates.values()) == {}
    assert port.on_spools(session, scene.spools.values()) == {}


def test_the_next_plate_has_its_spool_and_its_latest_start(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    found = port.next_planned(session)

    assert found is not None
    assert (found.planned_run_id, found.number, found.place) == (scene.runs["01"], "01", 1)
    assert times_of(found.starts_at) == "Thu 18:15"
    # Criterion 1: by then nothing else moves.
    assert times_of(found.latest_start_at) == "Thu 20:35"
    [line] = found.lines
    assert (line.spool_label, line.reserved_g) == ("Black A", Decimal(27))


def test_without_a_known_end_there_is_an_order_and_no_time(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    label_prints(session, monkeypatch)
    found = port.next_planned(session)

    assert found is not None
    assert (found.number, found.starts_at, found.latest_start_at) == ("01", None, None)


def test_a_sample_plan_beside_another_source_has_no_next_plate(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    follow(monkeypatch, is_demo=False)

    assert port.next_planned(session) is None
    # Its dates stay as they were planned.
    [first] = port.planned_plates(session, [scene.plates["01"]])[scene.plates["01"]]
    assert not first.is_next
    assert times_of(first.starts_at) == "Thu 18:15"


def test_a_plate_that_started_is_no_plate_to_print_any_more(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = saturday_evening(session, monkeypatch)
    waiting = port.planned_plates(session, scene.plates.values())
    of_runs = port.planned_runs(session, [scene.runs["01"], scene.runs["05"]])

    assert set(waiting) == {scene.plates[one] for one in ("05", "06", "07", "08", "09", "11")}
    assert of_runs[scene.runs["01"]].has_started
    assert not of_runs[scene.runs["05"]].has_started


# --- Results --------------------------------------------------------------------------------------


def test_a_result_that_leaves_enough_says_that_the_plan_still_fits(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 22:00")
    attempt = scene.finish("01")
    effect = port.effect_of_result(session, meant(scene, attempt, "01", "Black A"))

    assert effect is not None
    assert (effect.still_fits, effect.short, effect.not_sure_because_of) == (True, (), ())
    assert effect.pieces is not None
    assert (effect.pieces.project_id, effect.pieces.back_to_print) == (scene.project_id, None)


def test_a_print_outside_the_plan_leaves_it_unsure(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = label_prints(session, monkeypatch)
    scene.set_clock("2026-01-15 22:00")
    attempt = scene.finish("01")
    effect = port.effect_of_result(session, meant(scene, attempt, "01", "Black A"))

    assert effect is not None
    assert [one.name for one in effect.not_sure_because_of] == ["Two-tone label"]


def test_a_failure_brings_its_pieces_back(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = plate_06_failed(session, monkeypatch)
    attempt = session.scalars(
        select(Attempt).where(Attempt.planned_run_id == scene.runs["06"])
    ).one()
    [plate] = imports.plate_requirements(session, [scene.plates["06"]]).values()
    [content] = plate.contents
    effect = port.effect_of_result(
        session,
        ResultMeant(
            attempt.id,
            scene.runs["06"],
            {content.revision_id: 0},
            {scene.spools["Black B"]: Decimal(44)},
        ),
    )

    assert effect is not None and effect.pieces is not None
    assert effect.pieces.back_to_print is not None
    assert [one.pieces for one in effect.pieces.back_to_print] == [1]


def test_a_print_that_has_nothing_to_do_with_the_plan_says_nothing(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)

    assert (
        port.effect_of_result(
            session, ResultMeant(None, None, None, {scene.spools["Orange 1"]: Decimal(5)})
        )
        is None
    )


def test_a_plate_that_printed_on_without_its_plan_still_tells_its_pieces(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 20:00")
    attempt = scene.start("01")
    assert scene.plan_id is not None
    remove_plan(session, OWNER, scene.plan_id)
    [plate] = imports.plate_requirements(session, [scene.plates["01"]]).values()
    [content] = plate.contents
    effect = port.effect_of_result(
        session, ResultMeant(attempt.id, scene.runs["01"], {content.revision_id: 0}, {})
    )

    assert effect is not None and effect.pieces is not None
    assert (effect.has_plan, effect.still_fits) == (False, None)
    assert effect.pieces.project_id == scene.project_id
    assert effect.pieces.back_to_print is not None


# --- Spools ---------------------------------------------------------------------------------------


def test_a_weighing_says_what_the_plan_still_gets(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D4, criterion 36: 139 g on Black B is 11 g short for plate 06."""
    scene = accepted_plan(session, monkeypatch)
    black_b = scene.spools["Black B"]
    before = port.on_spools(session, [black_b])[black_b]

    assert (before.needs_g, before.still_fits, before.short_g) == (Decimal(150), True, None)
    assert [one.number for one in before.plates] == ["06"]

    weigh(scene, "Black B", "139")
    after = port.on_spools(session, [black_b])[black_b]

    assert (after.needs_g, after.still_fits, after.short_g) == (Decimal(150), False, Decimal(11))


# --- Figures --------------------------------------------------------------------------------------


def test_figures_that_need_no_more_are_still_enough(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    plate_id = scene.plates["04"]
    effect = port.effects_of_figures(session, [plate_id])[plate_id]
    [line] = effect.lines

    assert effect.still_fits
    assert (line.reserved_g, line.needed_g) == (Decimal(314), Decimal(314))
    assert line.more_g == 0


def test_figures_that_need_more_name_the_difference(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D3: 134.90 g needs 149 g, 2 g more than the 147 g that is reserved, and Black A has room."""
    scene = accepted_plan(session, monkeypatch)
    plate_id = scene.plates["05"]
    scene.enter_figures("05", "134.90")
    effect = port.effects_of_figures(session, [plate_id])[plate_id]
    [line] = effect.lines

    assert (line.reserved_g, line.needed_g) == (Decimal(147), Decimal(149))
    assert (line.more_g, line.room_g) == (Decimal(2), Decimal(18))
    assert effect.still_fits

    # Black B has 8 g left, and this needs 12 g more.
    scene.enter_figures("06", "146.4")
    assert (
        port.effects_of_figures(session, [scene.plates["06"]])[scene.plates["06"]].still_fits
        is False
    )


def test_figures_count_what_other_new_figures_ask_on_that_spool(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plates 07 and 08 each ask 10 g more on White, which has 19 g free: each alone would fit."""
    scene = accepted_plan(session, monkeypatch)

    for number in ("07", "08"):
        grams = (reserve_of(number) + 10 - 3) / Decimal("1.08")
        scene.enter_figures(number, str(grams.quantize(Decimal("0.01"), ROUND_FLOOR)))

    effects = port.effects_of_figures(session, [scene.plates["07"], scene.plates["08"]])

    for effect in effects.values():
        [line] = effect.lines
        assert (line.more_g, line.room_g, effect.still_fits) == (Decimal(10), Decimal(9), False)

    # Plate 04 has no new figures and needs nothing more.
    unchanged = port.effects_of_figures(session, [scene.plates["04"]])[scene.plates["04"]]
    assert unchanged.still_fits


# --- Earlier plans --------------------------------------------------------------------------------


def test_the_plan_at_the_start_of_a_print(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    accepted = plan_store.accepted_plan(session)
    assert accepted is not None and accepted.accepted_at is not None

    def plan_at(minutes: int) -> UUID | None:
        start = accepted_at + timedelta(minutes=minutes)
        found = port.plans_of_print(
            session,
            started_at=start,
            ended_at=start + timedelta(hours=1),
            recorded_at=start,
            is_demo=False,
        )

        return None if found.at_start is None else found.at_start.plan_id

    accepted_at = accepted.accepted_at
    assert (plan_at(-5), plan_at(5)) == (None, scene.plan_id)

    during = port.plans_of_print(
        session,
        started_at=accepted_at - timedelta(minutes=5),
        ended_at=None,
        recorded_at=accepted_at,
        is_demo=False,
    )
    assert during.accepted_during is not None
    assert during.accepted_during.reserved_g == 1209


def test_a_sample_print_from_before_the_sample_plan_has_none(
    session: Session, port: PlannerPort, monkeypatch: pytest.MonkeyPatch
) -> None:
    accepted_plan(session, monkeypatch)
    found = port.plans_of_print(
        session,
        started_at=at("2026-01-15 17:00"),
        ended_at=None,
        recorded_at=at("2026-12-01 12:00"),
        is_demo=True,
    )

    assert (found.at_start, found.accepted_during) == (None, None)


# --- As the pages get it --------------------------------------------------------------------------


def test_the_pages_of_a_print_and_a_spool_have_the_plan(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 20:00")
    attempt = scene.start("01")
    black_a = scene.spools["Black A"]
    session.commit()

    page = client.get(f"{API}/printer/prints/{attempt.id}").json()
    spool = client.get(f"{API}/filament/spools/{black_a}").json()

    assert page["planned"]["number"] == "01"
    assert [one["planned"]["number"] for one in spool["holds"]] == ["01", "05"]

    weighed = client.post(
        f"{API}/filament/spools/{scene.spools['Black B']}/weigh-ins/preview",
        json={"stated_net_g": "139"},
    ).json()
    assert weighed["plan"]["short_g"] == "11"


def test_new_hours_name_the_first_swap_that_no_longer_fits(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D9, criteria 10 and 34, on the times of the plan accepted at 18:00."""
    accepted_plan(session, monkeypatch)
    session.commit()
    settings = client.get(f"{API}/planner/settings").json()
    assert (settings["plan_effect"], settings["never_fit"]) == (None, [])

    saved = client.put(
        f"{API}/planner/settings",
        json={**changeable(settings), "prints_may_run_overnight": False},
    ).json()

    assert saved["plan_effect"]["reason"] == "prints_at_night"
    assert saved["plan_effect"]["plate"]["number"] == "02"
    assert [one["name"] for one in saved["never_fit"]] == ["Frame"]

    # Without the evenings during the week, the swap of this evening falls outside the hours.
    saved = client.put(
        f"{API}/planner/settings",
        json={**changeable(saved), "weekday_hours": [{"start": "07:00", "end": "08:00"}]},
    ).json()

    assert saved["plan_effect"]["reason"] == "swap_hours"
    assert saved["plan_effect"]["plate"]["number"] == "01"


def changeable(settings: dict[str, object]) -> dict[str, object]:
    shown_only = {
        "hours_owner",
        "updated_at",
        "updated_by",
        "timezone",
        "today",
        "plan_effect",
        "never_fit",
        "event_id",
    }

    return {name: value for name, value in settings.items() if name not in shown_only}
