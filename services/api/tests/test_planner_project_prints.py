"""Prints of a project while it is stopped, or while a plate is taken out or added anew (D5)."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings
from filamentry.library import service as library
from filamentry.planner import service as planner
from filamentry.planner import stopping
from filamentry.planner.models import RunRow
from filamentry.printer import filament_use, print_acts
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.administration import EntryKind, NewAdjustment
from filamentry.spools.contracts import ReservationState
from tests.filament_scene import follow
from tests.test_library_parts import wait_until_blocked
from tests.test_planner_items import BLACK, ITEMS, Shop, add, listed, new_shop, refused, shop
from tests.test_planner_stopping import (
    finished,
    open_again,
    remove,
    reserve,
    states_of,
    stop,
    undo,
)

__all__ = ["shop"]

ATTEMPTS = "/api/v1/printer/attempts"

pytestmark = pytest.mark.postgres


def running_print(shop: Shop, *, since: timedelta = timedelta()) -> Attempt:
    """Of the printer, not linked to anything. ``since``: how long ago it began."""
    attempt = shop.scene.start_print("Plate 1", 1)
    attempt.started_at = utc_now() - since
    shop.saved()

    return attempt


def link(client: TestClient, attempt: Attempt, plate_id: UUID, **more: Any) -> None:
    """As the page of a print does it."""
    body = {"version": attempt.version, "plate_id": str(plate_id), "not_used": [], **more}
    linked = client.put(f"{ATTEMPTS}/{attempt.id}/match", json=body)
    assert linked.status_code == 200, linked.text


def send(client: TestClient, attempt_id: UUID | str, what: str) -> str:
    """Returns the ID that Undo wants."""
    version = client.get(f"{ATTEMPTS}/{attempt_id}").json()["version"]
    done = client.post(f"{ATTEMPTS}/{attempt_id}/{what}", json={"version": version})
    assert done.status_code == 200, done.text
    undo_id: str = done.json()["undo_id"]

    return undo_id


def undo_print(client: TestClient, undo_id: str) -> None:
    undone = client.post("/api/v1/printer/undo", json={"undo_id": undo_id})
    assert undone.status_code == 200, undone.text


def log_confirmed(
    client: TestClient,
    plate_id: UUID,
    spool_id: str,
    *,
    ended: datetime | None = None,
    grams: str | None = "12.5",
    **more: Any,
) -> str:
    """A print with its result and its grams, that took an hour. Returns its ID."""
    ended = ended or utc_now()
    line = {"spool_id": spool_id, "channel": 1, "grams": grams, "provenance": "manual"}
    body = {
        "plate_id": str(plate_id),
        "result": "good",
        "started_at": (ended - timedelta(hours=1)).isoformat(),
        "ended_at": ended.isoformat(),
        "lines": [line],
        **more,
    }
    logged = client.post(ATTEMPTS, json=body)
    assert logged.status_code == 201, logged.text
    attempt_id: str = logged.json()["id"]

    return attempt_id


def free_on(shop: Shop, spool_id: str) -> tuple[Decimal | None, Decimal, Decimal | None]:
    """What new plates can get, what is reserved, and how much is short."""
    shop.session.expire_all()
    free = spools.free_filament(shop.session, [UUID(spool_id)])[UUID(spool_id)]

    return free.new_plates_g, free.reserved_g, free.short_g


# --- Linking at the same moment -------------------------------------------------------------------


def while_linking(
    session_factory: sessionmaker[Session],
    attempt: Attempt,
    plate_id: UUID,
    run_id: UUID,
    act: Callable[[], Any],
) -> Any:
    """Does this after the print was linked to its planned print, but before that is committed."""
    attempt_id, version = attempt.id, attempt.version

    with ThreadPoolExecutor(1) as pool:
        with unit_of_work(session_factory) as other:
            print_acts.link(
                other, OWNER, attempt_id, version, plate_id=plate_id, planned_run_id=run_id
            )
            other.flush()
            doing = pool.submit(act)
            wait_until_blocked(session_factory)

        return doing.result(timeout=20)


def test_stopping_sees_a_print_that_is_linked_at_the_same_moment(
    client: TestClient, shop: Shop, session_factory: sessionmaker[Session]
) -> None:
    plate = shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    reserve(shop, run_id, black, 17)
    attempt = running_print(shop)
    [item] = listed(client)

    stopped = while_linking(session_factory, attempt, plate, run_id, lambda: stop(client, item))

    assert stopped.status_code == 200, stopped.text
    freed_and_kept = (Decimal(stopped.json()["freed_g"]), Decimal(stopped.json()["kept_g"]))
    assert freed_and_kept == (Decimal(0), Decimal(17))
    assert states_of(shop, run_id) == [ReservationState.HELD]


def test_a_plate_whose_print_is_linked_at_the_same_moment_stays(
    client: TestClient, shop: Shop, session_factory: sessionmaker[Session]
) -> None:
    plate, _ = shop.plate(BLACK), shop.plate(BLACK)
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    attempt = running_print(shop)
    [item] = listed(client)

    removed = while_linking(
        session_factory, attempt, plate, run_id, lambda: remove(client, item, plate)
    )

    assert refused(removed) == "has_prints"


def test_adding_a_removed_plate_keeps_a_print_that_is_linked_at_the_same_moment(
    client: TestClient, shop: Shop, session_factory: sessionmaker[Session]
) -> None:
    plate, _ = shop.plate(BLACK), shop.plate(BLACK)
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    [item] = listed(client)
    assert remove(client, item, plate).status_code == 200
    attempt = running_print(shop)

    added = while_linking(
        session_factory,
        attempt,
        plate,
        run_id,
        lambda: add(client, shop, plate_ids=[str(plate)]),
    )

    assert added.status_code == 201, added.text
    prints = listed(client)[0]["plates"][0]["prints"]
    # The one that prints, and the one that was asked for.
    assert [(one["run_id"] == str(run_id), one["is_waiting"]) for one in prints] == [
        (True, False),
        (False, True),
    ]


@pytest.mark.parametrize("is_unlinked", [False, True])
def test_a_print_without_a_planned_print_is_linked_while_its_project_is_stopped(
    client: TestClient, shop: Shop, session_factory: sessionmaker[Session], is_unlinked: bool
) -> None:
    """Both take the spools before the model, or they would wait for each other in a circle."""
    first, second = shop.plate(BLACK), shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    add(client, shop)
    [item] = listed(client)
    # Its fit is taken back with the link, which needs the model.
    fits = {"revision_id": str(shop.revision_id), "good": 1, "failed": 0, "fit": "fit_confirmed"}
    attempt_id = log_confirmed(client, first, black, grams=None, contents=[fits])
    attempt = shop.session.get_one(Attempt, UUID(attempt_id))

    def change() -> None:
        if is_unlinked:
            send(client, attempt_id, "match/undo")
        else:
            link(client, attempt, second)

    with ThreadPoolExecutor(1) as pool:
        with unit_of_work(session_factory) as other:
            spools.lock_for_settlements(other, [], [UUID(black)])
            changing = pool.submit(change)
            wait_until_blocked(session_factory)
            stopping.stop_project(other, OWNER, UUID(item["project_id"]), version=item["version"])

        changing.result(timeout=20)

    assert finished(client)[0]["state"] == "stopped"


# --- Unlinking and removing a print after its project was stopped ---------------------------------


@pytest.mark.parametrize("has_ended", [False, True])
@pytest.mark.parametrize("is_stopped", [False, True])
def test_unlinking_a_print_frees_the_filament_of_a_stopped_project(
    client: TestClient, shop: Shop, has_ended: bool, is_stopped: bool
) -> None:
    plate = shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    reserve(shop, run_id, black, 17)
    attempt = running_print(shop)
    link(client, attempt, plate, planned_run_id=str(run_id))

    if has_ended:
        shop.session.refresh(attempt)
        shop.scene.end(attempt)
        shop.saved()

    if is_stopped:
        assert stop(client, listed(client)[0]).status_code == 200

    send(client, attempt.id, "match/undo")

    # In an open project the plate is to be printed again.
    expected = ReservationState.RELEASED if is_stopped else ReservationState.HELD
    assert states_of(shop, run_id) == [expected]


@pytest.mark.parametrize("status", ["started", "finished"])
def test_removing_a_logged_print_frees_the_filament_of_a_stopped_project(
    client: TestClient, shop: Shop, status: str
) -> None:
    plate = shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    reserve(shop, run_id, black, 17)
    shop.saved()
    body = {"plate_id": str(plate), "planned_run_id": str(run_id), "status": status}
    logged = client.post(ATTEMPTS, json=body)
    assert logged.status_code == 201, logged.text
    assert stop(client, listed(client)[0]).json()["kept_g"] is not None
    assert states_of(shop, run_id) != [ReservationState.RELEASED]

    send(client, logged.json()["id"], "remove")

    assert states_of(shop, run_id) == [ReservationState.RELEASED]


def test_removing_a_confirmed_print_reserves_nothing_for_a_stopped_project(
    client: TestClient, shop: Shop
) -> None:
    plate = shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    reserve(shop, run_id, black, 17)
    shop.saved()
    line = {"spool_id": black, "channel": 1, "grams": "12.5", "provenance": "manual"}
    body = {"plate_id": str(plate), "planned_run_id": str(run_id), "result": "good"}
    ended = utc_now()
    # After the spool was weighed.
    times = {
        "started_at": (ended - timedelta(hours=1)).isoformat(),
        "ended_at": ended.isoformat(),
    }
    logged = client.post(ATTEMPTS, json={**body, **times, "lines": [line]})
    assert logged.status_code == 201, logged.text
    assert states_of(shop, run_id) == [ReservationState.CONSUMED]
    stop(client, listed(client)[0])

    send(client, logged.json()["id"], "remove")

    assert states_of(shop, run_id) == [ReservationState.RELEASED]


# --- Undo of that ---------------------------------------------------------------------------------


@pytest.mark.parametrize("has_ended", [False, True])
def test_undo_of_unlinking_holds_the_filament_of_the_print_again(
    client: TestClient, shop: Shop, has_ended: bool
) -> None:
    plate = shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    reserve(shop, run_id, black, 17)
    attempt = running_print(shop)
    link(client, attempt, plate, planned_run_id=str(run_id))

    if has_ended:
        shop.session.refresh(attempt)
        shop.scene.end(attempt)
        # As the tracker does when it sees the end.
        spools.await_settlement(shop.session, run_id, filament_use.times_of(attempt))
        shop.saved()

    stop(client, listed(client)[0])
    states, free = states_of(shop, run_id), free_on(shop, black)

    undo_print(client, send(client, attempt.id, "match/undo"))

    assert states_of(shop, run_id) == states
    assert free_on(shop, black) == free


@pytest.mark.parametrize("status", ["started", "finished"])
def test_undo_of_removing_holds_the_filament_of_the_print_again(
    client: TestClient, shop: Shop, status: str
) -> None:
    plate = shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    reserve(shop, run_id, black, 17)
    shop.saved()
    body = {"plate_id": str(plate), "planned_run_id": str(run_id), "status": status}
    attempt_id = client.post(ATTEMPTS, json=body).json()["id"]
    stop(client, listed(client)[0])
    states, free = states_of(shop, run_id), free_on(shop, black)
    assert free[1] == 17

    undo_id = send(client, attempt_id, "remove")
    assert free_on(shop, black)[1] == 0
    undo_print(client, undo_id)

    assert states_of(shop, run_id) == states
    assert free_on(shop, black) == free


@pytest.mark.parametrize("what", ["match/undo", "remove"])
def test_undo_gives_a_confirmed_print_its_used_reservation_back(
    client: TestClient, shop: Shop, what: str
) -> None:
    plate = shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    reserve(shop, run_id, black, 17)
    shop.saved()
    attempt_id = log_confirmed(client, plate, black, planned_run_id=str(run_id))
    stop(client, listed(client)[0])
    free = free_on(shop, black)

    undo_print(client, send(client, attempt_id, what))

    assert states_of(shop, run_id) == [ReservationState.CONSUMED]
    assert free_on(shop, black) == free


@pytest.mark.parametrize("what", ["match/undo", "remove"])
def test_undo_holds_nothing_that_does_not_fit_any_more(
    client: TestClient, shop: Shop, what: str
) -> None:
    """The print then holds what any print outside the plan holds."""
    plate = shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    reserve(shop, run_id, black, 17)
    shop.saved()
    body = {"plate_id": str(plate), "planned_run_id": str(run_id), "status": "started"}
    attempt_id = client.post(ATTEMPTS, json=body).json()["id"]
    stop(client, listed(client)[0])
    undo_id = send(client, attempt_id, what)
    # The print that was unlinked may use any spool, so nothing can be reserved on this one.
    thrown_away = NewAdjustment(EntryKind.DISPOSAL, Decimal(490))
    spools.adjust_spool(shop.session, OWNER, UUID(black), thrown_away)
    shop.saved()

    undo_print(client, undo_id)

    assert states_of(shop, run_id) == [ReservationState.RELEASED]
    # Nobody knows which spool it uses, so new plates get nothing from any of them.
    assert free_on(shop, black) == (Decimal(0), Decimal(0), Decimal(0))


def test_undo_leaves_a_newer_reservation_of_the_plate_alone(client: TestClient, shop: Shop) -> None:
    plate = shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    reserve(shop, run_id, black, 17)
    shop.saved()
    body = {"plate_id": str(plate), "planned_run_id": str(run_id), "status": "started"}
    attempt_id = client.post(ATTEMPTS, json=body).json()["id"]
    [item] = listed(client)
    version = stop(client, item).json()["version"]
    undo_id = send(client, attempt_id, "remove")
    assert open_again(client, item, version).status_code == 200
    reserve(shop, run_id, black, 18)
    shop.saved()

    undo_print(client, undo_id)

    assert states_of(shop, run_id) == [ReservationState.RELEASED, ReservationState.HELD]
    assert free_on(shop, black)[1] == 18


# --- A print that was linked to the plate only ----------------------------------------------------


@pytest.mark.parametrize("has_ended", [False, True])
def test_a_print_linked_to_the_plate_only_counts(
    client: TestClient, shop: Shop, has_ended: bool
) -> None:
    plate, _ = shop.plate(BLACK), shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    reserve(shop, run_id, black, 17)
    attempt = running_print(shop)
    link(client, attempt, plate)

    if has_ended:
        shop.session.refresh(attempt)
        shop.scene.end(attempt)
        shop.saved()

    [item] = listed(client)
    assert refused(remove(client, item, plate)) == "has_prints"
    preview = client.get(f"{ITEMS}/{item['project_id']}/stop").json()
    assert preview["has_prints"] is True
    assert preview["kept"] == [{"plate_name": "Plate 1", "is_printing": not has_ended}]
    assert item["progress"] == {
        "is_printing": not has_ended,
        "has_print_to_confirm": has_ended,
        "holds_filament": True,
    }

    stopped = stop(client, item).json()

    # The print has a hold of its own: what was reserved for the planned one comes free.
    assert (Decimal(stopped["freed_g"]), stopped["can_undo"]) == (Decimal(17), False)
    assert states_of(shop, run_id) == [ReservationState.RELEASED]


def test_a_print_from_before_the_project_is_no_print_of_it(client: TestClient, shop: Shop) -> None:
    plate, _ = shop.plate(BLACK), shop.plate(BLACK)
    shop.spool("Black A")
    shop.saved()
    link(client, running_print(shop, since=timedelta(hours=1)), plate)
    add(client, shop)

    [item] = listed(client)
    assert item["progress"]["is_printing"] is False
    assert client.get(f"{ITEMS}/{item['project_id']}/stop").json()["has_prints"] is False
    assert remove(client, item, plate).status_code == 200


def has_prints(client: TestClient, item: dict[str, Any]) -> bool:
    preview = client.get(f"{ITEMS}/{item['project_id']}/stop").json()
    found: bool = preview["has_prints"]

    return found


def test_a_confirmed_print_linked_to_the_plate_only_counts(client: TestClient, shop: Shop) -> None:
    plate, _ = shop.plate(BLACK), shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    add(client, shop)
    attempt_id = log_confirmed(client, plate, black, started_at=utc_now().isoformat())

    [item] = listed(client)
    assert refused(remove(client, item, plate)) == "has_prints"
    assert has_prints(client, item)

    send(client, attempt_id, "remove")
    assert not has_prints(client, item)
    assert remove(client, item, plate).status_code == 200


def test_a_confirmed_print_counts_for_the_project_of_its_time(
    client: TestClient, shop: Shop
) -> None:
    plate, _ = shop.plate(BLACK), shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    log_confirmed(client, plate, black)
    client.post(ATTEMPTS, json={"imported": True, "status": "finished", "plate_id": str(plate)})
    add(client, shop)
    [older] = listed(client)
    assert not has_prints(client, older)

    stop(client, older)
    add(client, shop)
    [newer] = listed(client)
    assert newer["project_id"] != older["project_id"]
    link(client, running_print(shop), plate)

    assert has_prints(client, newer)
    assert listed(client)[0]["progress"]["is_printing"] is True
    assert finished(client)[0]["progress"]["is_printing"] is False


# --- Copies of a removed plate --------------------------------------------------------------------


def test_a_held_sample_print_is_no_copy_of_the_owners_own(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    follow(monkeypatch, is_demo=True)

    with library.recorded_as_demo(datetime(2026, 1, 10, tzinfo=UTC)):
        sample = new_shop(session, is_demo=True)

    _, second = sample.plate(BLACK), sample.plate(BLACK)
    black = sample.spool("Black A")
    sample.saved()
    held = add(client, sample).json()["run_ids"][1]
    reserve(sample, UUID(held), black, 17, simulated=True)
    sample.saved()
    assert remove(client, listed(client)[0], second).status_code == 200

    monkeypatch.delenv("FILAMENTRY_REPLAY_URL")
    get_settings.cache_clear()
    own = add(client, sample, plate_ids=[str(second)])

    assert own.status_code == 201, own.text
    [own_id] = own.json()["run_ids"]
    assert own_id != held
    assert session.get_one(RunRow, UUID(own_id)).is_demo is False
    assert states_of(sample, UUID(held)) == [ReservationState.HELD]
    assert [one["run_id"] for one in listed(client)[0]["plates"][1]["prints"]] == [own_id]

    # The next sample print is the one that still holds its filament.
    follow(monkeypatch, is_demo=True)
    again = add(client, sample, plate_ids=[str(second)])
    assert again.json()["run_ids"] == [held]


def test_a_removed_plate_that_still_holds_filament_gets_the_copies_that_are_asked(
    client: TestClient, shop: Shop
) -> None:
    _, second = shop.plate(BLACK), shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    runs = add(client, shop, sets=3).json()["run_ids"][1::2]

    for run_id in runs:
        reserve(shop, UUID(run_id), black, 17)

    shop.saved()
    remove(client, listed(client)[0], second)

    again = add(client, shop, plate_ids=[str(second)]).json()["run_ids"]

    [item] = listed(client)
    assert [len(plate["prints"]) for plate in item["plates"]] == [3, 1]
    assert again == runs[:1]
    uses = planner.uses_of(shop.session, [shop.model_id])[shop.model_id]
    assert uses.prints_waiting == 4
    # The accepted plan keeps its grams until there is a new one.
    assert {states_of(shop, UUID(one))[0] for one in runs} == {ReservationState.HELD}

    more = add(client, shop, plate_ids=[str(second)], sets=3).json()["run_ids"]

    assert more[:2] == runs[1:]
    assert [len(plate["prints"]) for plate in listed(client)[0]["plates"]] == [3, 4]


def test_a_copy_printed_since_the_plate_was_removed_comes_first(
    client: TestClient, shop: Shop
) -> None:
    _, second = shop.plate(BLACK), shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    held, printed = add(client, shop, sets=2).json()["run_ids"][1::2]
    reserve(shop, UUID(held), black, 17)
    shop.saved()
    remove(client, listed(client)[0], second)
    link(client, running_print(shop), second, planned_run_id=printed)

    add(client, shop, plate_ids=[str(second)])

    prints = listed(client)[0]["plates"][1]["prints"]
    assert [(one["run_id"], one["copy_number"]) for one in prints] == [(printed, 1), (held, 2)]


def test_a_plate_with_copies_added_since_it_came_back_is_not_taken_out_again(
    client: TestClient, shop: Shop
) -> None:
    _, second = shop.plate(BLACK), shop.plate(BLACK)
    shop.saved()
    add(client, shop)
    removed = remove(client, listed(client)[0], second).json()
    put_back = undo(client, removed["event_id"]).json()
    add(client, shop, plate_ids=[str(second)])

    taken_out = undo(client, put_back["event_id"])

    assert refused(taken_out) == "cannot_be_undone"
    assert taken_out.json()["context"]["reason"] == "changed_since"
    assert [len(plate["prints"]) for plate in listed(client)[0]["plates"]] == [1, 2]


def test_a_removed_plate_counts_as_planned_while_undo_can_bring_it_back(
    client: TestClient, shop: Shop
) -> None:
    _, second = shop.plate(BLACK), shop.plate(BLACK)
    shop.saved()
    before = utc_now()
    add(client, shop)
    removed = remove(client, listed(client)[0], second).json()

    # Else the file with this plate could be taken back, and Undo would bring back nothing.
    assert planner.are_planned(shop.session, plate_ids=[second], revision_ids=[])
    assert planner.were_planned_since(shop.session, [second], before)
    assert undo(client, removed["event_id"]).status_code == 200


# --- What a row may say ---------------------------------------------------------------------------


def test_a_project_says_whether_it_holds_filament(client: TestClient, shop: Shop) -> None:
    shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    nothing = {"is_printing": False, "has_print_to_confirm": False, "holds_filament": False}
    assert listed(client)[0]["progress"] == nothing

    reserve(shop, run_id, black, 17)
    shop.saved()
    assert listed(client)[0]["progress"] == {**nothing, "holds_filament": True}

    stop(client, listed(client)[0])
    assert finished(client)[0]["progress"] == nothing
