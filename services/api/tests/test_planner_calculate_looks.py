"""What is only looked at: previews, the nights, start now and the choice of a spool."""

from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.demo.data import at
from filamentry.library import service as library
from filamentry.planner import service as planner
from filamentry.planner.calculating import previews
from filamentry.planner.plan_contracts import CauseCode, DraftKind
from filamentry.planner.plan_models import CalculationRow, PlanRow
from filamentry.planner.preferences import VALUE_FIELDS, stored_value
from filamentry.planner.problem.basis import basis_now
from filamentry.planner.schemas_draft import FilamentChange
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from tests.planner_scene import (
    PlannerScene,
    accepted_plan,
    label_prints,
    open_project,
    saturday_evening,
)
from tests.test_planner_calculate_support import (
    PLANNER,
    add_fit_checks,
    add_model,
    calculate,
    change_draft,
    new_plan,
    reservations,
    runs_by_number,
    spool_names,
    the_label_ends,
    use_the_draft_table,
)

pytestmark = pytest.mark.postgres


@pytest.fixture
def evening(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[PlannerScene]:
    """Thursday 18:16, with a plan, while the label prints until 19:01."""
    use_the_draft_table(monkeypatch)
    scene = label_prints(session, monkeypatch)
    add_fit_checks(scene)
    the_label_ends(session)
    session.commit()
    before = reservations(session)
    plans = session.scalar(select(func.count()).select_from(PlanRow))

    yield scene

    # Whatever a test looked at: nothing was reserved, and nothing was planned.
    session.rollback()
    session.expire_all()
    assert reservations(session) == before
    assert session.scalar(select(func.count()).select_from(PlanRow)) == plans


def rules(session: Session, **changes: Any) -> dict[str, Any]:
    settings = planner.get_preferences(session)
    values = {name: stored_value(getattr(settings, name)) for name in VALUE_FIELDS}

    return {**values, "version": settings.version, **changes}


def preview(client: TestClient, change: dict[str, Any]) -> dict[str, Any]:
    found = client.post(f"{PLANNER}/previews", json={"change": change})
    assert found.status_code == 200, found.text
    view: dict[str, Any] = found.json()

    return view


# --- Previews -------------------------------------------------------------------------------------


def test_rules_that_make_the_frame_impossible(client: TestClient, evening: PlannerScene) -> None:
    settings = rules(evening.session, prints_may_run_overnight=False)
    view = preview(client, {"kind": "rules", "settings": settings})

    assert [one["name"] for one in view["too_long_for_a_day"]] == ["Frame"]
    assert view["longest_between_nights_s"] == (15 * 60 + 45) * 60
    assert view["no_plan"]["broken"][0]["plate"]["name"] == "Frame"
    assert (view["totals"], view["offer"]) == (None, None)

    # With an exception for it there is a plan.
    allowed = [str(evening.plates["04"])]
    view = preview(
        client,
        {"kind": "rules", "settings": settings, "always_overnight_plate_ids": allowed},
    )
    assert view["no_plan"] is None
    assert view["totals"]["last_print_ends_at"].startswith("2026-01-21T08:49")


def test_a_pin_before_it_is_saved(client: TestClient, evening: PlannerScene) -> None:
    pin = {"kind": "pin", "run_id": str(evening.runs["06"]), "place": 3}
    view = preview(client, {"kind": "draft", "changes": [pin]})

    assert not view["is_same_as_accepted"]
    assert view["totals"]["visits"] == 6
    assert evening.runs["06"] in {
        type(evening.runs["06"])(one["plate"]["run_id"]) for one in view["moves"]
    }
    assert evening.session.scalar(select(func.count()).select_from(CalculationRow)) == 0


def test_the_new_weight_of_black_c(client: TestClient, evening: PlannerScene) -> None:
    """D5, criterion 16, and the offer that "Accept change" sends back."""
    session = evening.session
    weigh(evening, "Black C", net_g="160", moment="2026-01-15 18:16")
    view = previews.preview_now(session)
    assert view.offer is not None
    plan = previews.plan_of_offer(session, view.offer)
    names = spool_names(evening, plan)

    assert plan.causes[0].code is CauseCode.CALCULATED_AGAIN
    assert names["10"] == "Black D"
    assert view.totals is not None
    assert view.totals_before is not None
    assert view.totals.last_print_ends_at is not None
    assert f"{view.totals.last_print_ends_at:%a %H:%M}" == "Mon 08:49"

    # Another weight since: that plan isn't there any more.
    weigh(evening, "Black C", net_g="170", moment="2026-01-15 18:17")

    with pytest.raises(ConflictError) as refused:
        previews.plan_of_offer(session, view.offer)

    assert refused.value.code == "plan_changed"


def weigh(scene: PlannerScene, spool: str, *, net_g: str, moment: str) -> None:
    spools.record_reading(
        scene.session,
        OWNER,
        scene.spools[spool],
        NewReading(rough_net_g=Decimal(net_g), place_at=at(moment)),
    )
    scene.session.flush()


def test_a_test_that_doesnt_fit_moves_what_waits_for_it(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 11 and "What then moves": the repeat holds its place with old grams, and every
    time after it is tentative. The answer isn't saved."""
    use_the_draft_table(monkeypatch)
    evening = accepted_plan(session, monkeypatch)
    add_fit_checks(evening)
    evening.set_clock("2026-01-16 07:01")
    evening.finish("01")
    evening.finish("02")
    evening.session.commit()
    part_id = next(iter(evening_parts(evening)))
    view = preview(
        client,
        {
            "kind": "fit",
            "run_id": str(evening.runs["01"]),
            "part_ids": [str(part_id)],
            "new_version_at": "2026-01-16T17:00:00Z",
        },
    )
    names = {str(spool_id): name for name, spool_id in evening.spools.items()}
    spool_of = {
        row["plate"]["number"]: names[row["lines"][0]["spool"]["spool_id"]]
        for row in view["rows"]
        if not row["has_started"]
    }
    # Without the grams of the label there is more than one assignment for the others.
    assert (spool_of["01"], spool_of["05"]) == ("Black C", "Black C")
    [repeat] = [row for row in view["rows"] if row["plate"]["try_number"] == 2]
    assert [row["left_out"] for row in view["rows"] if row["left_out"]] == []
    after = [row for row in view["rows"] if (row["place"] or 0) > repeat["place"]]

    assert (repeat["status"], repeat["is_placeholder"]) == ("waits_for_slice", True)
    assert repeat["times"]["starts_at"] == "2026-01-16T17:15:00Z"
    assert not repeat["times"]["start_is_tentative"]
    assert repeat["times"]["end_is_tentative"]
    assert after
    assert all(row["times"]["start_is_tentative"] for row in after)
    assert view["totals"]["last_print_ends_at"].startswith("2026-01-19T21:15")
    assert view["offer"] is not None

    # Accepting compares the plan with how things stand before it saves the answer.
    offered = previews.plan_of_offer(session, view["offer"])
    assert offered.basis == basis_now(session)
    assert offered.causes[0].code is CauseCode.DID_NOT_FIT


def evening_parts(scene: PlannerScene) -> list[Any]:
    return [one.part_id for one in library.parts_of(scene.session, scene.model_id)]


# --- Nights ---------------------------------------------------------------------------------------


def test_three_nights_side_by_side(
    client: TestClient, session_factory: sessionmaker[Session], evening: PlannerScene
) -> None:
    """D5, criteria 6 and 7."""
    answer = calculate(client, session_factory, "/nights")
    fastest, quiet, still = answer["nights"]["plans"]

    assert (answer["kind"], answer["outcome"]) == ("nights", "new_plan")
    assert answer["nights"]["headline"] == "No finishes at night costs 2 h 49 min"
    assert [one["is_accepted_plan"] for one in (fastest, quiet, still)] == [True, False, False]
    assert quiet["totals"]["last_print_ends_at"].startswith("2026-01-19T19:49")
    assert (quiet["totals"]["visits"], quiet["totals"]["night_ends"]) == (6, 0)
    assert [one["name"] for one in still["exceptions"]] == ["Frame"]
    assert still["totals"]["last_print_ends_at"].startswith("2026-01-21T08:49")
    assert (still["totals"]["visits"], still["nights_printing"]) == (10, 1)


# --- Start now ------------------------------------------------------------------------------------


def start_now(client: TestClient, back: str) -> dict[str, Any]:
    found = client.get(f"{PLANNER}/start-now", params={"back": back, "limit": 50})
    assert found.status_code == 200, found.text
    view: dict[str, Any] = found.json()

    return view


def test_back_at_ten_while_the_label_prints(client: TestClient, evening: PlannerScene) -> None:
    """D5, criterion 17."""
    add_model(evening, "Split Ethernet sleeve", "12.7", 52)
    evening.session.commit()
    view = start_now(client, "22:00")
    [test] = view["fits"]
    others = {one["name"]: one for one in view["does_not_fit"]}

    assert (test["number"], test["effect"]) == ("01", "next_in_plan")
    assert clock(test["times"]["ends_at"]) == "21:25"
    assert others["Split Ethernet sleeve"]["reason"] == "spool_in_use"
    assert others["Split Ethernet sleeve"]["spool"]["label"] == "Black A"
    assert others["Split Ethernet sleeve"]["in_use_by"] == "Two-tone label"
    assert others["Short four-bay gauge"]["reason"] == "too_long"
    assert clock(others["Short four-bay gauge"]["ends_at"]) == "22:08"
    assert clock(view["back_at"]) == "22:00"


def test_a_sleeve_on_saturday_evening_delays_the_plan(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 38: by 11 h, to Monday 20:49."""
    use_the_draft_table(monkeypatch)
    scene = saturday_evening(session, monkeypatch)
    add_model(scene, "Split Ethernet sleeve", "12.7", 52)
    scene.set_clock("2026-01-17 20:57")
    session.commit()
    view = start_now(client, "23:00")
    [sleeve] = [one for one in view["fits"] if one["name"] == "Split Ethernet sleeve"]

    # Without the grams of the label Black A has room for it as well.
    assert sleeve["spools"][0]["label"] in ("Black A", "Black C")
    assert (sleeve["effect"], sleeve["delays_plan_s"]) == ("delays_plan", 11 * 60 * 60)
    assert clock(sleeve["plan_ends_now_at"]) == "20:49"


@pytest.mark.parametrize("is_released", [False, True])
def test_a_plate_whose_reservation_doesnt_hold_any_more_cant_start(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch, is_released: bool
) -> None:
    """160 g on Black A, with 147 g of it for Front hood. The plan still says 27 g for 01."""
    use_the_draft_table(monkeypatch)
    scene = accepted_plan(session, monkeypatch)
    session.commit()
    assert start_now(client, "22:00")["fits"][0]["number"] == "01"

    weigh(scene, "Black A", net_g="160", moment="2026-01-15 18:00")

    if is_released:
        spools.replace_reservations(session, OWNER, release_runs=[scene.runs["01"]], reserve=[])

    session.commit()
    view = start_now(client, "22:00")
    [test] = [one for one in view["does_not_fit"] if one["number"] == "01"]

    assert "01" not in [one["number"] for one in view["fits"]]
    assert (test["reason"], test["spool"]["label"], test["short_g"]) == (
        "too_little_filament",
        "Black A",
        "14",
    )


def test_a_time_before_now_is_tomorrow(client: TestClient, evening: PlannerScene) -> None:
    assert start_now(client, "07:30")["back_at"].startswith("2026-01-16T06:30")


def clock(moment: str) -> str:
    local = datetime.fromisoformat(moment).astimezone(at("2026-01-15").tzinfo)

    return f"{local:%H:%M}"


# --- Choosing a spool -----------------------------------------------------------------------------


def choices_for(client: TestClient, scene: PlannerScene, *numbers: str) -> dict[str, Any]:
    first, *others = (str(scene.runs[number]) for number in numbers)
    found = client.get(f"{PLANNER}/plates/{first}/spools", params={"also": others})
    assert found.status_code == 200, found.text
    view: dict[str, Any] = found.json()

    return view


def verdicts(view: dict[str, Any]) -> dict[str, str]:
    [group] = view["groups"]

    return {one["spool"]["label"]: one["verdict"] for one in group["choices"]}


def test_a_spool_in_use_is_only_for_the_plate_that_had_it(
    client: TestClient, evening: PlannerScene
) -> None:
    """D5, criterion 29."""
    tests = choices_for(client, evening, "01")
    lower = choices_for(client, evening, "10")

    assert verdicts(tests) == {
        "Black A": "fits",
        "Black C": "too_little",
        "Black B": "too_little",
        "Black D": "too_little",
        "White": "other_colour",
        "Orange 1": "other_material",
    }
    assert verdicts(lower)["Black A"] == "in_use"
    assert verdicts(lower)["Black C"] == "fits"
    [group] = lower["groups"]
    by_name = {one["spool"]["label"]: one for one in group["choices"]}
    assert by_name["Black A"]["in_use_by"] == "Two-tone label"
    assert (by_name["Black C"]["is_planned"], by_name["Black C"]["free_g"]) == (True, "176")
    assert (by_name["Black B"]["needed_g"], by_name["Black B"]["short_g"]) == ("162", "154")


@pytest.mark.parametrize(("net_g", "short_g"), [("160", "2"), ("50", "112")])
def test_a_spool_with_less_on_it_than_is_reserved_doesnt_fit(
    client: TestClient, evening: PlannerScene, net_g: str, short_g: str
) -> None:
    """D5, criterion 16: what the plate holds there isn't all on the spool any more."""
    weigh(evening, "Black C", net_g=net_g, moment="2026-01-15 18:16")
    evening.session.commit()
    [group] = choices_for(client, evening, "10")["groups"]
    [black_c] = [one for one in group["choices"] if one["spool"]["label"] == "Black C"]

    assert black_c["is_planned"]
    assert (black_c["verdict"], black_c["free_g"], black_c["short_g"]) == (
        "too_little",
        net_g,
        short_g,
    )


def test_no_spool_holds_these_plates_together(client: TestClient, evening: PlannerScene) -> None:
    view = choices_for(client, evening, "10", "11")

    assert view["none_holds_all"]
    assert len(view["plates"]) == 2
    [group] = view["groups"]
    assert group["choices"][0]["needed_g"] == "320"


# --- More of what counts --------------------------------------------------------------------------


def test_a_plate_held_to_a_spool_in_use_isnt_planned(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criteria 29 and 39: a must rule is never relaxed silently."""
    use_the_draft_table(monkeypatch)
    scene = open_project(session, monkeypatch)
    scene.set_clock("2026-01-15 18:16")
    scene.start_label()
    the_label_ends(session)
    assert scene.project_id is not None
    change_draft(
        session,
        FilamentChange(
            kind=DraftKind.FILAMENT,
            project_id=scene.project_id,
            plate_id=scene.plates["01"],
            channel=1,
            always_spool_id=scene.spools["Black A"],
        ),
    )
    run = runs_by_number(scene, new_plan(session))["01"]

    assert run.left_out is not None
    assert (run.left_out.reason, run.left_out.spool_id) == (
        "spool_in_use",
        scene.spools["Black A"],
    )
