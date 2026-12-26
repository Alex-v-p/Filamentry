"""What fills in on the tiles, the spools in the printer, and the spool of a typed code."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.catalogue import service as catalogue
from filamentry.catalogue.schemas import ModelFacts
from filamentry.core.signals import Reading, SignalState
from filamentry.imports import service as imports
from filamentry.planner.contracts import MaterialState
from filamentry.printer import service as printer
from filamentry.printer.contracts import (
    ActiveAttempt,
    PrintEnd,
    SourceKind,
    SourceState,
    UnsettledPrint,
)
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotChange, SlotKind
from filamentry.spools.slots import NO_PRINTER
from tests.test_catalogue_support import BLACK, WHITE, MadeLibrary, made_library
from tests.test_spools_support import add_spool

__all__ = ["made_library"]

pytestmark = pytest.mark.postgres

URL = "/api/v1/catalogue"
NOW = datetime(2026, 1, 15, 17, 16, tzinfo=UTC)


def unsettled(
    end: PrintEnd,
    *revision_ids: UUID,
    plate_id: UUID | None = None,
    usage_confirmed: bool = False,
) -> UnsettledPrint:
    return UnsettledPrint(
        attempt_id=uuid4(),
        name="Two-tone label",
        end=end,
        is_demo=False,
        planned_run_id=None,
        plate_id=plate_id,
        revision_ids=revision_ids,
        started_at=NOW,
        seen_running_until=NOW,
        ended_by=None,
        usage_confirmed=usage_confirmed,
        filaments=(),
    )


def set_prints(monkeypatch: pytest.MonkeyPatch, *prints: UnsettledPrint) -> None:
    active = [
        ActiveAttempt(
            attempt_id=one.attempt_id,
            printer_id=uuid4(),
            label=one.name,
            plate_id=one.plate_id,
            contents=(),
            planned_run_id=None,
            simulated=False,
            started_at=NOW,
            expected_finish_at=None,
            progress_pct=Reading[float](state=SignalState.FRESH, value=24, observed_at=NOW),
        )
        for one in prints
        if one.end is not PrintEnd.ENDED
    ]
    monkeypatch.setattr(printer, "unsettled_prints", lambda session: list(prints))
    monkeypatch.setattr(printer, "active_attempts", lambda session: active)


# --- Tiles ----------------------------------------------------------------------------------------


def facts_of(session: Session, model_id: UUID) -> ModelFacts:
    [facts] = catalogue.facts(session, [model_id])

    return facts


def test_prints_are_found_by_their_plate_and_by_the_parts_on_it(
    made_library: MadeLibrary, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    by_plate = made_library.add("Hook", BLACK)
    plate_id = made_library.plate(by_plate, "1", {BLACK: "10"})
    by_part = made_library.add("Comb", BLACK)
    idle = made_library.add("Rail", BLACK)
    set_prints(
        monkeypatch,
        unsettled(PrintEnd.NOT_KNOWN, plate_id=plate_id),
        unsettled(PrintEnd.ENDED, by_part.revisions[None]),
        unsettled(PrintEnd.ENDED, by_part.revisions[None]),
        # Its result is known; only its grams aren't.
        unsettled(PrintEnd.ENDED, by_part.revisions[None], usage_confirmed=True),
    )

    printing = facts_of(session, by_plate.model_id).prints.value
    assert printing is not None and printing.running is not None
    assert (printing.running.name, printing.running.progress_pct.value) == ("Two-tone label", 24)

    waiting = facts_of(session, by_part.model_id).prints.value
    assert waiting is not None
    assert (waiting.running, waiting.to_confirm) == (None, 2)

    nothing = facts_of(session, idle.model_id).prints.value
    assert nothing is not None and nothing.to_confirm == 0


def test_a_total_says_which_plate_is_unknown(made_library: MadeLibrary, session: Session) -> None:
    model = made_library.add("Sample", BLACK, WHITE)
    made_library.plate(model, "1", {BLACK: "12.50"})
    made_library.plate(model, "2", {BLACK: None, WHITE: "5"})

    filament = facts_of(session, model.model_id).filament.value

    assert filament is not None
    assert (filament.grams.known_g, filament.grams.is_complete) == (Decimal("12.5"), False)
    assert [plate.number for plate in filament.grams.unknown_plates] == ["2"]
    assert filament.on_hand.state is MaterialState.CANNOT_JUDGE


def test_one_group_that_fails_leaves_the_others(
    made_library: MadeLibrary,
    session: Session,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = made_library.add("Hook", BLACK)
    session.commit()

    def broken(session: Session) -> list[UnsettledPrint]:
        session.execute(text("SELECT * FROM a_table_that_is_not_there"))
        return []

    monkeypatch.setattr(printer, "unsettled_prints", broken)
    [facts] = client.get(f"{URL}/facts", params={"model_ids": str(model.model_id)}).json()

    assert facts["prints"] == {"state": "unavailable", "value": None}
    assert facts["files"]["state"] == "ready"
    # Nothing is planned, and that is known.
    assert facts["plan"] == {"state": "ready", "value": None}


def test_at_most_100_models_are_asked_at_once(client: TestClient) -> None:
    asked = [("model_ids", str(uuid4())) for _ in range(101)]

    assert client.get(f"{URL}/facts", params=asked).status_code == 422


# --- What is in the printer -----------------------------------------------------------------------


def set_source(
    monkeypatch: pytest.MonkeyPatch, kind: SourceKind, printer_id: UUID | None = None
) -> None:
    channels = (1, 2) if printer_id else ()
    source = SourceState(kind, printer_id, NOW, channels)
    monkeypatch.setattr(printer, "source_state", lambda session: source)


def test_c47_the_slots_in_their_order_with_what_is_unknown(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    printer_id = uuid4()
    set_source(monkeypatch, SourceKind.OWN, printer_id)
    spool_id = add_spool(session, "Black A", 192)
    change = SlotChange(printer_id, SlotKind.FEEDER, 1, spool_id)
    spools.assign_slot(session, OWNER, change)
    session.commit()

    answer = client.get(f"{URL}/slots").json()

    assert [(slot["channel"], slot["content"]) for slot in answer["slots"]] == [
        (1, "spool"),
        (2, "unknown"),
    ]
    assert answer["slots"][0]["spool"] == {
        "spool_id": str(spool_id),
        "label": "Black A",
        "code": "B-01",
    }
    assert answer["holder"]["content"] == "unknown"
    assert answer["can_be_chosen"]


def test_slots_that_were_never_reported_are_said_to_be_unknown(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = SourceState(SourceKind.OWN, uuid4(), NOW, has_unreported_slots=True)
    monkeypatch.setattr(printer, "source_state", lambda session: source)

    answer = client.get(f"{URL}/slots").json()

    assert (answer["slots"], answer["slots_known"]) == ([], False)
    assert answer["can_be_chosen"]


def test_c48_without_a_printer_only_a_spool_on_the_holder_can_be_chosen(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_source(monkeypatch, SourceKind.OFF)
    answer = client.get(f"{URL}/slots").json()
    assert (answer["has_printer"], answer["can_be_chosen"]) == (False, False)

    spool_id = add_spool(session, "Black A", 192)
    change = SlotChange(NO_PRINTER, SlotKind.EXTERNAL, None, spool_id)
    spools.assign_slot(session, OWNER, change)
    session.commit()

    answer = client.get(f"{URL}/slots").json()
    assert (answer["has_printer"], answer["can_be_chosen"]) == (False, True)
    assert answer["holder"]["spool"]["label"] == "Black A"


# --- Suggestions ----------------------------------------------------------------------------------


def test_c32_a_whole_code_offers_its_spool_above_the_models(
    client: TestClient, session: Session
) -> None:
    add_spool(session, "Black A", None)
    session.commit()

    def offered(typed: str) -> Any:
        return client.get(f"{URL}/suggestions", params={"text": typed}).json()["spool"]

    assert offered("b01")["spool"]["label"] == "Black A"
    # Never weighed is unknown, not 0.
    assert offered("B-01")["net_g"] is None
    assert offered("B-0") is None


def test_the_folder_and_files_that_are_read_come_from_the_imports(
    made_library: MadeLibrary, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = made_library.add("Hook", BLACK)
    known = imports.model_facts(session, [model.model_id])[model.model_id]
    offline = type(known)(known.plates, folder_offline_since=NOW, is_being_added=True)
    monkeypatch.setattr(imports, "model_facts", lambda session, ids: {ids[0]: offline})

    files = facts_of(session, model.model_id).files.value

    assert files is not None
    assert (files.folder_offline_since, files.is_being_added) == (NOW, True)
