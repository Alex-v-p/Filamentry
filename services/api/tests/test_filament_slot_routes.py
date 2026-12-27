"""The routes about slots: the answer to a reported colour, and the preview of a late swap."""

from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.filament import service as filament
from filamentry.filament.schemas_slots import ConfirmedPrint, SlotChangeRequest
from filamentry.spools.contracts import SlotContent, SlotKind
from tests.filament_scene import Scene, at, empty_scene, enclosure_scene, follow

pytestmark = pytest.mark.postgres

URL = "/api/v1/filament"


@pytest.fixture(autouse=True)
def _followed(monkeypatch: pytest.MonkeyPatch) -> None:
    follow(monkeypatch)


def keyed() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4())}


# --- "White is right" -----------------------------------------------------------------------------


def colour_note(client: TestClient, channel: int) -> object:
    slots = client.get(f"{URL}/slots").json()["slots"]

    return next(one["colour_note"] for one in slots if one["channel"] == channel)


def test_undo_takes_back_exactly_the_answer_about_that_colour(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    with session_factory.begin() as session:
        scene = enclosure_scene(session)
        scene.report_slots(
            {"channel": 1, "colour_name": "#C2362C"}, {"channel": 2, "colour_name": "#C2362C"}
        )
        printer_id = str(scene.printer.id)
        in_slots = {1: str(scene.spools["Black A"]), 2: str(scene.spools["White"])}

    def keep(channel: int) -> object:
        body = {
            "printer_id": printer_id,
            "slot_kind": "feeder",
            "channel": channel,
            "spool_id": in_slots[channel],
            "reported_colour": "Red",
        }
        answer = client.put(f"{URL}/slots/colour-answer", json=body, headers=keyed())
        assert answer.status_code == 200, answer.text

        return answer.json()["event_id"]

    first = keep(1)
    second = keep(2)

    assert (colour_note(client, 1), colour_note(client, 2)) == (None, None)
    # Saying it again changes nothing, so there is nothing to undo.
    assert keep(1) is None

    undone = client.post(f"{URL}/undo/{first}", json={}, headers=keyed())

    assert undone.status_code == 200, undone.text
    assert second not in (None, first)
    assert (colour_note(client, 1), colour_note(client, 2)) == ("Red", None)


# --- A swap that was entered late -----------------------------------------------------------------


@pytest.fixture
def late_swap(session_factory: sessionmaker[Session]) -> tuple[str, list[ConfirmedPrint]]:
    """Black C was in slot 1 all along: two prints were confirmed on Black A."""
    with session_factory.begin() as session:
        scene: Scene = empty_scene(session)
        scene.add("Black A", 192)
        scene.add("Black C", 176)
        scene.load(1, "Black A")
        clip = scene.end(scene.start_print("Test clip", 1))
        label = scene.end(scene.start_print("Label", 1, started="19:00", seen="19:10"), "19:30")
        scene.confirm(clip, {"Black A": "6"})
        scene.confirm(label, {"Black A": "5"})
        # Corrected, so that the numbers of the two prints differ.
        scene.confirm(label, {"Black A": "4"}, corrects=label.settlement_number)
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

        return str(scene.spools["Black C"]), changed.confirmed_prints


def swap_query(to_spool: str, prints: list[ConfirmedPrint]) -> dict[str, str | list[str]]:
    return {
        "to_spool_id": to_spool,
        "attempt_id": [str(one.attempt_id) for one in prints],
        "settlement_number": [str(one.settlement_number) for one in prints],
        "from_spool_id": [str(one.from_spool.id) for one in prints],
        "channel": [str(one.channel or 0) for one in prints],
    }


def test_the_preview_of_a_late_swap_reads_each_print_with_its_own_number(
    client: TestClient, late_swap: tuple[str, list[ConfirmedPrint]]
) -> None:
    to_spool, prints = late_swap
    assert len({one.settlement_number for one in prints}) == 2

    answer = client.get(f"{URL}/slots/late-swap/preview", params=swap_query(to_spool, prints))

    assert answer.status_code == 200, answer.text
    result = answer.json()
    assert (len(result["moved"]), result["left_out"], result["event_ids"]) == (2, [], [])
    amounts = {
        one["spool"]["label"]: (Decimal(one["before"]["net_g"]), Decimal(one["after"]["net_g"]))
        for one in result["spools"]
    }
    assert amounts == {
        "Black A": (Decimal(182), Decimal(192)),
        "Black C": (Decimal(176), Decimal(166)),
    }


@pytest.mark.parametrize(
    "short_list", ["attempt_id", "settlement_number", "from_spool_id", "channel"]
)
def test_a_late_swap_with_unequal_lists_is_refused(
    client: TestClient, late_swap: tuple[str, list[ConfirmedPrint]], short_list: str
) -> None:
    query = swap_query(*late_swap)
    query[short_list] = query[short_list][:1]

    answer = client.get(f"{URL}/slots/late-swap/preview", params=query)

    assert answer.status_code == 422
