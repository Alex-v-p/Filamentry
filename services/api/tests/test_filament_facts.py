"""The facts and previews that the Filament pages show without working out grams themselves."""

from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.filament import service as filament
from filamentry.filament.schemas_list import FilamentList, ListView, SpoolRow
from filamentry.filament.schemas_slots import LateSwapMove, LateSwapRequest, SlotChangeRequest
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Printer
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, UsedUpObstacle, WeighedWhen
from filamentry.spools.contracts import SlotContent, SlotKind
from filamentry.spools.free_filament_types import FreeUnknownUntil, HoldPhase
from tests.filament_scene import Scene, at, empty_scene, enclosure_scene, follow

pytestmark = pytest.mark.postgres

URL = "/api/v1/filament"


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)

    return enclosure_scene(session)


@pytest.fixture
def ids(session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    follow(monkeypatch)

    with session_factory.begin() as session:
        scene = enclosure_scene(session)

        return {name: str(spool_id) for name, spool_id in scene.spools.items()}


def keyed() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4())}


def ask(scene: Scene, **view: object) -> FilamentList:
    return filament.list_filament(scene.session, ListView.model_validate(view))


def row_of(scene: Scene, name: str) -> SpoolRow:
    return next(row for row in ask(scene).items if row.spool.label == name)


def weigh(scene: Scene, spool: str, **reading: Any) -> None:
    spools.record_reading(scene.session, OWNER, scene.spools[spool], NewReading(**reading))


# --- The list and the slots -----------------------------------------------------------------------


def test_a_total_of_spools_of_which_nothing_is_known_has_no_grams(scene: Scene) -> None:
    scene.add("Sage 1", None, material="PLA")

    total = ask(scene, material=["PLA"]).free_total

    assert total is not None
    assert (total.free_g, total.most_on_one_g) == (None, None)


def test_a_short_spool_counts_as_a_known_0_g(scene: Scene) -> None:
    scene.add("Sage 1", 200, material="PLA")
    scene.reserve("Sage 1", "Plate 09", "150", "135")
    weigh(scene, "Sage 1", gross_g=Decimal(300))

    total = ask(scene, material=["PLA"]).free_total

    assert total is not None
    assert (total.free_g, total.most_on_one_g) == (Decimal(0), Decimal(0))


def test_each_row_says_why_it_cannot_be_used_up(scene: Scene) -> None:
    scene.add("Spare", 100)

    reserved = row_of(scene, "Black A").cannot_be_used_up

    assert reserved is not None
    assert reserved.obstacle is UsedUpObstacle.OPEN_RESERVATIONS
    assert reserved.reserved_g == Decimal(174)
    assert sorted(reserved.plates) == ["Plate 01", "Rear sleeve"]
    assert row_of(scene, "Spare").cannot_be_used_up is None


def test_a_spool_with_only_a_colour_code_gets_the_name_it_is_compared_by(scene: Scene) -> None:
    details = spools.get_spool(scene.session, scene.spools["Black A"])
    described = details.description
    spools.update_spool(
        scene.session,
        OWNER,
        scene.spools["Black A"],
        type(described)(described.label, "PETG", colour_hex="#2a2d2b"),
        version_read=details.version,
    )

    spool = row_of(scene, "Black A").spool

    assert (spool.colour_name, spool.derived_colour_name) == (None, "Black")
    assert row_of(scene, "Black B").spool.derived_colour_name is None


def test_a_slot_says_that_its_spool_was_weighed_before_the_running_print(scene: Scene) -> None:
    scene.start_print("Two-tone label", 1)

    slots = filament.filament_slots(scene.session).slots

    assert [one.is_before_running_print for one in slots[:2]] == [True, False]


# --- One spool ------------------------------------------------------------------------------------


def test_a_plate_that_prints_from_another_spool_says_how_far_that_print_is(scene: Scene) -> None:
    attempt = scene.start_print("Clip test", 1, run="Lower panel")
    planned = filament.spool_page(scene.session, scene.spools["Black C"]).holds[0]

    assert planned.phase is HoldPhase.ON_ANOTHER_SPOOL
    assert planned.other_phase is HoldPhase.RUNNING

    scene.end(attempt, state=AttemptState.FAILED)
    planned = filament.spool_page(scene.session, scene.spools["Black C"]).holds[0]

    assert (planned.other_phase, planned.result) == (HoldPhase.ENDED, AttemptState.FAILED)
    assert planned.started_at == at("18:01")


def test_a_print_on_another_spool_still_waits_after_that_spool_was_weighed(scene: Scene) -> None:
    scene.end(scene.start_print("Clip test", 1, run="Lower panel"))
    # The weighing contains the whole print, so nothing holds Black A for it any more.
    weigh(scene, "Black A", gross_g=Decimal(385), measured_at=at("19:00"))

    [planned] = filament.spool_page(scene.session, scene.spools["Black C"]).holds

    assert planned.other_phase is HoldPhase.ENDED
    assert [one.label for one in planned.other_spools] == ["Black A"]


def test_only_an_uncounted_weighing_is_named_as_the_reason_for_at_most(scene: Scene) -> None:
    attempt = scene.start_print("Two-tone label", 1)
    spool_id = scene.spools["Black A"]
    weigh(
        scene,
        "Black A",
        gross_g=Decimal(388),
        measured_at=at("18:12"),
        when=WeighedWhen.NOT_SURE,
        during_attempt_id=attempt.id,
    )

    assert filament.spool_page(scene.session, spool_id).amount.uncounted_weighing_is_reason

    weigh(
        scene,
        "Black A",
        gross_g=Decimal(386),
        measured_at=at("18:14"),
        when=WeighedWhen.AFTER_START,
        during_attempt_id=attempt.id,
    )
    amount = filament.spool_page(scene.session, spool_id).amount

    assert amount.is_upper_bound and not amount.uncounted_weighing_is_reason


def test_history_gives_the_typed_grams_of_a_weighing_that_is_not_counted(scene: Scene) -> None:
    attempt = scene.start_print("Two-tone label", 1)
    weigh(
        scene,
        "Black A",
        rough_net_g=Decimal(150),
        corrects_amount=True,
        when=WeighedWhen.NOT_SURE,
        during_attempt_id=attempt.id,
    )

    history = filament.spool_history(scene.session, scene.spools["Black A"], limit=24, offset=0)
    line = next(one for one in history.items if one.not_counted is not None)

    assert (line.stated_g, line.corrects_amount) == (Decimal(150), True)


# --- Answers that carry their entry, and deleting -------------------------------------------------


def test_the_history_names_what_undo_takes_back(client: TestClient, ids: dict[str, str]) -> None:
    spool = ids["Black B"]
    added = client.post(
        f"/api/v1/spools/{spool}/adjustments",
        json={"kind": "receipt", "grams": "5"},
        headers=keyed(),
    ).json()

    [line, *_] = client.get(f"{URL}/spools/{spool}/history").json()["items"]
    assert line["undo_event_id"] == added["event_id"]

    client.post(f"{URL}/undo/{added['event_id']}", json={}, headers=keyed())
    lines = client.get(f"{URL}/spools/{spool}/history").json()["items"]

    assert [one["undo_event_id"] for one in lines if one["id"] == line["id"]] == [None]


def test_a_weighing_that_brought_the_empty_weight_is_not_undone_from_that_line(
    client: TestClient, ids: dict[str, str]
) -> None:
    spool = client.post(
        "/api/v1/spools",
        json={"label": "Sage 1", "material": "PLA", "reading": {"gross_g": "640"}},
        headers=keyed(),
    ).json()
    weighed = client.post(
        f"{URL}/spools/{spool['id']}/weigh-ins",
        json={"gross_g": "630", "tare_g": "200"},
        headers=keyed(),
    )
    assert weighed.status_code == 201, weighed.text

    lines = client.get(f"{URL}/spools/{spool['id']}/history").json()["items"]
    [change] = [line for line in lines if line["kind"] == "empty_weight_changed"]
    newest_weighing = next(line for line in lines if line["gross_g"] == "630")

    assert change["undo_event_id"] is None
    assert newest_weighing["undo_event_id"] == weighed.json()["event_id"]


def test_a_new_empty_weight_says_what_is_short_and_names_its_entry(
    client: TestClient, ids: dict[str, str]
) -> None:
    url = f"/api/v1/spools/{ids['Black B']}/tare"

    preview = client.post(f"{url}/preview", json={"tare_g": "219"}).json()
    saved = client.put(url, json={"tare_g": "219"}, headers=keyed()).json()

    # 359 g on the scale less 219 g leaves 140 g for a plate that reserves 150 g.
    assert (preview["after"]["short_g"], preview["event_id"]) == ("10", None)
    assert not preview["after"]["short_is_at_least"]
    assert saved["event_id"] is not None


def test_a_new_empty_weight_during_a_print_only_gives_bounds(scene: Scene) -> None:
    attempt = scene.start_print("Rear sleeve", 1, run="Rear sleeve")
    weigh(
        scene,
        "Black A",
        gross_g=Decimal(388),
        measured_at=at("18:12"),
        when=WeighedWhen.AFTER_START,
        during_attempt_id=attempt.id,
    )

    after = spools.preview_tare_correction(
        scene.session, scene.spools["Black A"], Decimal(370)
    ).after

    # 18 g at most for plate 01, which needs 27 g. The 147 g of the print itself don't count.
    assert (after.net_g, after.is_upper_bound) == (Decimal(18), True)
    assert (after.short_g, after.short_is_at_least) == (Decimal(9), True)
    assert after.free_unknown_until is FreeUnknownUntil.PRINT_ENDS


def test_only_a_used_up_spool_that_no_print_used_is_deleted(
    client: TestClient, session_factory: sessionmaker[Session], ids: dict[str, str]
) -> None:
    with session_factory.begin() as session:
        scene = Scene(session, session.scalars(select(Printer)).one())
        spool_id = scene.add("Black E", 100)

    url = f"{URL}/spools/{spool_id}"
    assert client.delete(url, headers=keyed()).json()["code"] == "spool_in_use"

    client.post(f"{URL}/used-up", json={"spool_ids": [str(spool_id)]}, headers=keyed())
    assert client.get(url).json()["can_be_deleted"]

    key = keyed()
    first = client.delete(url, headers=key)

    assert (first.status_code, client.delete(url, headers=key).json()) == (200, first.json())
    assert client.get(url).status_code == 404


# --- Previews -------------------------------------------------------------------------------------


@pytest.mark.parametrize(("gross_g", "left_g"), [("1214", "1000"), ("150", None)])
def test_the_filament_left_of_a_new_spool(
    client: TestClient, ids: dict[str, str], gross_g: str, left_g: str | None
) -> None:
    answer = client.get(
        f"{URL}/new-spool/filament-left", params={"gross_g": gross_g, "tare_g": "214"}
    )

    assert answer.json() == {"net_g": left_g}


def test_asking_what_adding_would_do_stores_nothing(
    client: TestClient, ids: dict[str, str]
) -> None:
    url = f"{URL}/spools/{ids['Black B']}"

    answer = client.get(f"{url}/adjustments/preview", params={"kind": "disposal", "grams": "8"})

    assert (answer.json()["before"]["net_g"], answer.json()["after"]["net_g"]) == ("158", "150")
    assert client.get(url).json()["amount"]["net_g"] == "158"
    assert client.get(f"{url}/history").json()["total"] == 1


def test_asking_what_a_late_swap_would_do_moves_nothing(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    follow(monkeypatch)
    scene = empty_scene(session)
    scene.add("Black A", 192)
    scene.add("Black C", 176)
    scene.load(1, "Black A")
    clip = scene.end(scene.start_print("Test clip", 1))
    scene.confirm(clip, {"Black A": "6"})
    changed = filament.change_slot(
        session,
        OWNER,
        SlotChangeRequest(
            printer_id=scene.printer.id,
            slot_kind=SlotKind.FEEDER,
            channel=1,
            content=SlotContent.SPOOL,
            spool_id=scene.spools["Black C"],
            since=at("18:00"),
        ),
    )
    [confirmed] = changed.confirmed_prints
    move = LateSwapMove(
        attempt_id=confirmed.attempt_id,
        settlement_number=confirmed.settlement_number,
        from_spool_id=confirmed.from_spool.id,
    )

    preview = filament.preview_late_swap(
        session, LateSwapRequest(to_spool_id=scene.spools["Black C"], moves=[move])
    )

    after = {one.spool.label: (one.before.net_g, one.after.net_g) for one in preview.spools}
    assert after == {
        "Black A": (Decimal(186), Decimal(192)),
        "Black C": (Decimal(176), Decimal(170)),
    }
    assert preview.event_ids == []
    assert [amount for amount, _ in scene.amounts("Black A", "Black C")] == [186, 176]
