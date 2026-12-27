"""Stopping a project, opening it again, and taking a plate out of it (D5)."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.library import service as library
from filamentry.planner import service as planner
from filamentry.planner.contracts import ModelInPlan
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.printer.contracts import AttemptState
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationLine, ReservationState
from tests.test_activity_sentences_support import the_entry, written_out
from tests.test_planner_items import BLACK, ITEMS, Shop, add, entries, listed, refused, shop

__all__ = ["shop"]

UNDO = "/api/v1/planner/undo"

pytestmark = pytest.mark.postgres


def post(client: TestClient, path: str, version: int, key: str | None = None) -> Any:
    return client.post(
        f"{ITEMS}/{path}",
        json={"version": version},
        headers={"Idempotency-Key": key or str(uuid4())},
    )


def stop(client: TestClient, item: dict[str, Any], key: str | None = None) -> Any:
    return post(client, f"{item['project_id']}/stop", item["version"], key)


def open_again(client: TestClient, item: dict[str, Any], version: int, key: str = "") -> Any:
    return post(client, f"{item['project_id']}/open", version, key or None)


def remove(client: TestClient, item: dict[str, Any], plate_id: UUID, key: str | None = None) -> Any:
    path = f"{item['project_id']}/plates/{plate_id}/remove"

    return post(client, path, item["version"], key)


def undo(client: TestClient, event_id: str) -> Any:
    return client.post(f"{UNDO}/{event_id}", headers={"Idempotency-Key": str(uuid4())})


def finished(client: TestClient) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = client.get(ITEMS, params={"show": "finished"}).json()["items"]

    return items


def detail_of(entry: dict[str, Any]) -> str:
    return "".join(part["text"] for part in entry["detail"])


def without_version(item: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in item.items() if name != "version"}


def reserve(
    shop: Shop, run_id: UUID, spool_id: str, grams: int, *, simulated: bool = False
) -> None:
    line = ReservationLine(
        planned_run_id=run_id,
        spool_id=UUID(spool_id),
        channel=1,
        reserved_g=Decimal(grams),
        estimate_g=Decimal("12.50"),
        estimate_provenance=Provenance.MANUAL,
        label="Plate 1",
        simulated=simulated,
    )
    spools.replace_reservations(shop.session, OWNER, release_runs=[], reserve=[line])


def states_of(shop: Shop, run_id: UUID) -> list[ReservationState]:
    shop.session.expire_all()

    return [one.state for one in spools.reservations_for_runs(shop.session, [run_id])[run_id]]


# --- Stopping and opening again -------------------------------------------------------------------


def test_a_stopped_project_stands_under_finished_and_comes_back_as_it_was(
    client: TestClient, shop: Shop
) -> None:
    plate = shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    spool = {"plate_id": str(plate), "channel": 1, "spool_id": black}
    add(client, shop, sets=2, spools=[spool])
    [before] = listed(client)

    stopped = stop(client, before)

    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["can_undo"] is True
    assert listed(client) == []
    [item] = finished(client)
    assert (item["project_id"], item["state"]) == (before["project_id"], "stopped")
    assert item["closed_at"] is not None
    assert planner.uses_of(shop.session, [shop.model_id])[shop.model_id] == ModelInPlan()

    assert open_again(client, before, stopped.json()["version"]).status_code == 200
    [after] = listed(client)
    assert without_version(after) == without_version(before)
    assert finished(client) == []


def test_stopping_and_opening_again_are_written_down(client: TestClient, shop: Shop) -> None:
    """D9, "project"."""
    shop.plate(BLACK)
    shop.saved()
    add(client, shop)
    [item] = listed(client)
    version = stop(client, item).json()["version"]
    open_again(client, item, version)

    stopped = the_entry(shop.session, "project.stopped")
    opened = the_entry(shop.session, "project.opened_again")
    assert written_out(stopped.sentence) == "Stopped [Two-piece sample]"
    assert written_out(opened.sentence) == "Opened [Two-piece sample] again"
    [shown] = entries(client, "project.stopped")
    assert (detail_of(shown), shown["topic"]) == ("Nothing was printed yet.", "plans")


def test_the_same_request_twice_changes_nothing_more(client: TestClient, shop: Shop) -> None:
    shop.plate(BLACK)
    shop.saved()
    add(client, shop)
    [item] = listed(client)

    first, again = (stop(client, item, key="stop-it-once") for _ in range(2))
    assert again.json() == first.json()
    assert len(entries(client, "project.stopped")) == 1

    version = first.json()["version"]
    opened = [open_again(client, item, version, key="open-it-once") for _ in range(2)]
    assert opened[0].json() == opened[1].json()
    assert len(entries(client, "project.opened_again")) == 1
    # A late repeat of the first request doesn't stop it again.
    stop(client, item, key="stop-it-once")
    assert len(listed(client)) == 1


def test_two_devices_stop_it_once(client: TestClient, shop: Shop) -> None:
    shop.plate(BLACK)
    shop.saved()
    add(client, shop)
    [item] = listed(client)

    with ThreadPoolExecutor(4) as devices:
        responses = list(devices.map(lambda _: stop(client, item), range(4)))

    assert sorted(one.status_code for one in responses) == [200, 409, 409, 409]
    assert {refused(one) for one in responses if one.status_code == 409} == {"not_open"}
    assert len(entries(client, "project.stopped")) == 1


def test_copies_added_on_another_device_are_not_stopped_unseen(
    client: TestClient, shop: Shop
) -> None:
    shop.plate(BLACK)
    shop.saved()
    add(client, shop)
    [seen] = listed(client)
    add(client, shop)

    assert refused(stop(client, seen)) == "changed_elsewhere"
    assert listed(client)[0]["prints_total"] == 2


def test_only_a_stopped_project_is_opened_again(client: TestClient, shop: Shop) -> None:
    shop.plate(BLACK)
    shop.saved()
    add(client, shop)
    [item] = listed(client)

    assert refused(open_again(client, item, item["version"])) == "not_stopped"
    unknown = {**item, "project_id": str(uuid4())}
    assert stop(client, unknown).status_code == 404


def test_a_project_of_a_deleted_model_stays_stopped(client: TestClient, shop: Shop) -> None:
    shop.plate(BLACK)
    shop.saved()
    add(client, shop)
    [item] = listed(client)
    version = stop(client, item).json()["version"]
    library.set_archived(shop.session, OWNER, shop.model_id, True)
    shop.saved()
    deleted = client.delete(f"/api/v1/catalogue/models/{shop.model_id}")
    assert deleted.status_code == 200, deleted.text

    assert refused(open_again(client, item, version)) == "model_gone"
    assert finished(client)[0]["model_name"] is None


def test_filament_of_prints_that_have_not_started_comes_free(
    client: TestClient, shop: Shop
) -> None:
    shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    reserve(shop, run_id, black, 17)
    shop.saved()
    [item] = listed(client)

    preview = client.get(f"{ITEMS}/{item['project_id']}/stop").json()
    assert (preview["prints_freed"], Decimal(preview["freed_g"])) == (1, Decimal(17))
    assert states_of(shop, run_id) == [ReservationState.HELD]

    stopped = stop(client, item).json()

    assert Decimal(stopped["freed_g"]) == 17
    # The grams can be in use by the time that somebody presses Undo.
    assert stopped["can_undo"] is False
    assert states_of(shop, run_id) == [ReservationState.RELEASED]


@pytest.mark.parametrize("has_ended", [False, True])
def test_a_print_goes_on_or_waits_and_keeps_its_filament(
    client: TestClient, shop: Shop, has_ended: bool
) -> None:
    """K27.32: only what hasn't started comes free."""
    plate = shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    started, waiting = (UUID(one) for one in add(client, shop, sets=2).json()["run_ids"])
    reserve(shop, started, black, 17)
    reserve(shop, waiting, black, 18)
    shop.scene.runs["Plate 1"] = started
    attempt = shop.scene.start_print("Plate 1", 1, run="Plate 1", plate_id=plate)

    if has_ended:
        shop.scene.end(attempt)

    shop.saved()
    [item] = listed(client)
    held = states_of(shop, started)

    preview = client.get(f"{ITEMS}/{item['project_id']}/stop").json()
    assert preview["kept"] == [{"plate_name": "Plate 1", "is_printing": not has_ended}]

    stopped = stop(client, item).json()

    assert (Decimal(stopped["freed_g"]), Decimal(stopped["kept_g"])) == (Decimal(18), Decimal(17))
    assert stopped["can_undo"] is False
    assert states_of(shop, started) == held
    assert states_of(shop, waiting) == [ReservationState.RELEASED]
    shop.session.refresh(attempt)
    expected = AttemptState.SUCCEEDED if has_ended else AttemptState.RUNNING
    assert (attempt.state, attempt.planned_run_id) == (expected, started)
    [entry] = entries(client, "project.stopped")
    assert detail_of(entry) == "What is printed stays."


# --- Taking a plate out ---------------------------------------------------------------------------


def plates_of(client: TestClient) -> list[str]:
    return [plate["plate_id"] for plate in listed(client)[0]["plates"]]


def test_a_plate_is_taken_out_put_back_and_taken_out_again(client: TestClient, shop: Shop) -> None:
    first, second = shop.plate(BLACK), shop.plate(BLACK)
    shop.saved()
    add(client, shop, sets=2)
    [before] = listed(client)

    done, again = (remove(client, before, second, key="take-it-out") for _ in range(2))

    assert done.status_code == 200, done.text
    assert again.json() == done.json()
    assert plates_of(client) == [str(first)]
    assert planner.uses_of(shop.session, [shop.model_id])[shop.model_id].prints_waiting == 2
    [entry] = entries(client, "project.plate_removed")
    assert entry["undo"]["availability"] == "possible"
    sentence = written_out(the_entry(shop.session, "project.plate_removed").sentence)
    assert sentence == "Removed plate 2 of [Two-piece sample] from the project"

    put_back = undo(client, done.json()["event_id"])
    assert put_back.status_code == 200, put_back.text
    assert listed(client)[0]["plates"] == before["plates"]

    assert undo(client, put_back.json()["event_id"]).status_code == 200
    assert plates_of(client) == [str(first)]


def test_the_only_plate_that_is_left_stays(client: TestClient, shop: Shop) -> None:
    first, second = shop.plate(BLACK), shop.plate(BLACK)
    shop.saved()
    add(client, shop)
    [item] = listed(client)
    assert remove(client, item, first).status_code == 200

    # The other device still sees both plates.
    assert refused(remove(client, item, second)) == "changed_elsewhere"
    [now] = listed(client)
    only = remove(client, now, second)

    assert refused(only) == "only_plate"
    assert only.json()["detail"] == "This is the only plate. Stop the project instead."


def test_a_plate_with_a_print_stays(client: TestClient, shop: Shop) -> None:
    plate, _ = shop.plate(BLACK), shop.plate(BLACK)
    shop.spool("Black A")
    shop.saved()
    shop.scene.runs["Plate 1"] = UUID(add(client, shop).json()["run_ids"][0])
    shop.scene.start_print("Plate 1", 1, run="Plate 1", plate_id=plate)
    shop.saved()

    [item] = listed(client)
    assert refused(remove(client, item, plate)) == "has_prints"


def test_a_removed_plate_that_is_added_anew_starts_again(client: TestClient, shop: Shop) -> None:
    _, second = shop.plate(BLACK), shop.plate(BLACK)
    shop.saved()
    add(client, shop, sets=3)
    [item] = listed(client)
    event_id = remove(client, item, second).json()["event_id"]

    assert add(client, shop, plate_ids=[str(second)]).status_code == 201

    [item] = listed(client)
    assert [len(plate["prints"]) for plate in item["plates"]] == [3, 1]
    assert undo(client, event_id).json()["code"] == "cannot_be_undone"
    runs = select(RunRow).where(RunRow.plate_id == second)
    assert len(shop.session.scalars(runs).all()) == 1


def test_a_plate_comes_back_in_a_project_that_was_stopped_since(
    client: TestClient, shop: Shop, session: Session
) -> None:
    _, second = shop.plate(BLACK), shop.plate(BLACK)
    shop.saved()
    add(client, shop)
    [item] = listed(client)
    removed = remove(client, item, second).json()
    stop(client, {**item, "version": removed["version"]})

    assert undo(client, removed["event_id"]).status_code == 200
    assert len(finished(client)[0]["plates"]) == 2
    session.expire_all()
    assert session.scalars(select(ProjectRow)).one().state == "stopped"
