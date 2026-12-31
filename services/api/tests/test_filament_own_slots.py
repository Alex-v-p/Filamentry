"""The owner's own slots: the same ones with the source "Off" and with the own printer (D4, criteria
65 to 67, and D1, criterion 48)."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings
from filamentry.core.signals import Provenance, Reading, SignalState
from filamentry.demo import removal
from filamentry.demo.loading import load
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewRevision
from filamentry.planner import service as planner
from filamentry.planner.explain import plan_views
from filamentry.planner.follow.slots import SlotStep, SlotSteps
from filamentry.planner.plan_contracts import (
    Cause,
    CauseCode,
    NewPlan,
    PlanBasis,
    PlanLine,
    PlanMadeWith,
    PlanRun,
    PlanTotals,
    StoredPlan,
)
from filamentry.planner.problem.build import ask
from filamentry.planner.shelf import Shelf
from filamentry.printer import filament_use, signals
from filamentry.printer import service as printer
from filamentry.printer.contracts import ObservedChannel, PrinterStatus
from filamentry.printer.models import Printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import OWN_SLOTS, SlotChange, SlotContent, SlotKind
from tests.filament_scene import Scene, at, empty_scene
from tests.test_filament_late_swap_routes import Desk, grams, keyed
from tests.test_printer_results_support import Workshop, workshop
from tests.test_printer_support import look

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]

URL = "/api/v1/filament/slots"
REPLAY_URL = "http://replay.internal.test:8793"
UNKNOWN = ("unknown", None, None)


@dataclass
class Owner:
    """What the owner sees and does, and what the source does meanwhile."""

    client: TestClient
    factory: sessionmaker[Session]
    monkeypatch: pytest.MonkeyPatch
    spools: dict[str, UUID] = field(default_factory=dict)

    # --- The page ---

    def page(self) -> dict[str, Any]:
        response = self.client.get(URL)
        assert response.status_code == 200, response.text
        found: dict[str, Any] = response.json()

        return found

    def slots(self) -> dict[int | None, tuple[str, str | None, str | None]]:
        """Per slot, and None for the spool holder: the content, the spool and since when."""
        page = self.page()

        return {
            one["channel"]: (one["content"], one["spool"] and one["spool"]["label"], one["since"])
            for one in (*page["slots"], page["holder"])
        }

    def put(self, slot: int | None, content: str, spool_id: UUID | None = None) -> dict[str, Any]:
        body = {
            "printer_id": self.page()["printer_id"],
            "slot_kind": "external" if slot is None else "feeder",
            "channel": slot,
            "content": content,
            "spool_id": None if spool_id is None else str(spool_id),
        }
        response = self.client.put(URL, json=body, headers=keyed())
        assert response.status_code == 200, response.text
        found: dict[str, Any] = response.json()

        return found

    # --- The source ---

    def source(self, kind: str) -> None:
        for name in ("FILAMENTRY_CC2_ENABLED", "FILAMENTRY_REPLAY_URL"):
            self.monkeypatch.delenv(name, raising=False)

        if kind == "own":
            self.monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")
        elif kind == "demo":
            self.monkeypatch.setenv("FILAMENTRY_REPLAY_URL", REPLAY_URL)

        get_settings.cache_clear()
        assert self.page()["source"] == kind

    def connect(self) -> None:
        """An own printer that was looked at, and said nothing yet."""
        with self.factory.begin() as session:
            empty_scene(session)

        self.source("own")

    def reports(self, *channels: int, state: SignalState = SignalState.FRESH) -> None:
        """What a look at the printer stores, and what follows from it."""
        now = utc_now()
        value = tuple(ObservedChannel(channel=one, condition="loaded") for one in channels)
        has_value = state is SignalState.FRESH
        reading: Reading[tuple[ObservedChannel, ...]] = Reading(
            state=state,
            value=value if has_value else None,
            observed_at=now if has_value else None,
            provenance=Provenance.OBSERVED if has_value else None,
        )
        seen = look(0, PrinterStatus.IDLE, progress=0).model_copy(
            update={"observed_at": now, "channels": reading}
        )

        with self.factory.begin() as session:
            row = session.query(Printer).filter(Printer.simulated.is_(False)).one()
            row.signals = signals.updated_signals(row.signals, seen)
            filament_use.end_missing_slots(session, row, seen)


@pytest.fixture
def owner(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Iterator[Owner]:
    """The source is "Off", and no printer was ever connected."""
    with session_factory.begin() as session:
        scene = empty_scene(session)
        scene.add("Black A", 192)
        scene.add("Black C", 176)
        scene.add("White", 584)
        session.delete(scene.printer)

    yield Owner(client, session_factory, monkeypatch, dict(scene.spools))

    get_settings.cache_clear()


# --- Criteria 65 to 67 ----------------------------------------------------------------------------


def test_c65_with_off_the_four_slots_and_the_holder_are_there_and_unknown(owner: Owner) -> None:
    assert owner.slots() == {1: UNKNOWN, 2: UNKNOWN, 3: UNKNOWN, 4: UNKNOWN, None: UNKNOWN}

    saved = owner.put(1, "spool", owner.spools["Black A"])
    page = owner.page()

    assert saved["event_id"] is not None
    assert owner.slots()[1][:2] == ("spool", "Black A")
    # Nothing that would say something about a printer.
    assert not any(one["in_use"] or one["colour_note"] for one in page["slots"])
    assert (page["active_channel"], page["active_seen_at"]) == (None, None)
    assert (page["has_unreported_slots"], page["source"]) == (False, "off")

    undone = owner.client.post(
        f"/api/v1/filament/undo/{saved['event_id']}", json={"also": []}, headers=keyed()
    )
    assert undone.status_code == 200, undone.text
    assert owner.slots()[1] == UNKNOWN


def test_c66_what_was_set_stays_through_every_change_of_the_source(owner: Owner) -> None:
    owner.put(1, "spool", owner.spools["Black A"])
    owner.put(2, "empty")
    owner.put(None, "spool", owner.spools["White"])
    mine = owner.slots()
    assert (mine[2][0], mine[3], mine[4]) == ("empty", UNKNOWN, UNKNOWN)

    # Set up, but never looked at.
    owner.source("own")
    assert owner.slots() == mine

    # Looked at, before its first report.
    owner.connect()
    assert owner.slots() == mine

    owner.reports(1, 2, 3, 4)
    assert owner.slots() == mine

    # A report without slots, one with fewer, and one of a printer that has none.
    owner.reports()
    assert owner.slots() == mine
    owner.reports(1)
    assert owner.slots() == mine
    owner.reports(state=SignalState.UNSUPPORTED)
    assert owner.slots() == mine

    # A lost connection.
    owner.reports(state=SignalState.UNAVAILABLE)
    assert owner.slots() == mine

    owner.source("off")
    assert owner.slots() == mine
    owner.source("own")
    assert owner.slots() == mine


@pytest.mark.parametrize("last", ["fewer", "none", "no slots at all"])
def test_only_slots_beyond_the_four_end_when_they_are_no_longer_reported(
    owner: Owner, last: str
) -> None:
    owner.put(1, "spool", owner.spools["Black A"])
    mine = owner.slots()
    owner.connect()
    owner.reports(1, 2, 3, 4, 5, 6)
    assert owner.slots() == {**mine, 5: UNKNOWN, 6: UNKNOWN}

    owner.put(5, "spool", owner.spools["Black C"])
    owner.reports(state=SignalState.UNAVAILABLE)
    assert owner.slots()[5][:2] == ("spool", "Black C")
    assert owner.slots()[6] == UNKNOWN

    if last == "no slots at all":
        owner.reports(state=SignalState.UNSUPPORTED)
    else:
        owner.reports(*([1, 2, 3, 4] if last == "fewer" else []))

    assert owner.slots() == mine

    page = owner.client.get(f"/api/v1/filament/spools/{owner.spools['Black C']}").json()
    assert page["slot"] is None
    assert [(one["channel"], one["loaded_until"] is None) for one in page["slots"]] == [(5, False)]


def test_c67_loading_and_removing_the_demo_leaves_the_own_slots_alone(owner: Owner) -> None:
    owner.put(1, "spool", owner.spools["Black A"])
    owner.put(2, "empty")
    mine = owner.slots()

    owner.monkeypatch.setenv("FILAMENTRY_REPLAY_URL", REPLAY_URL)
    get_settings.cache_clear()
    load(owner.factory)
    owner.source("demo")
    of_demo = owner.slots()
    # The names "Black A" and "White" are the owner's already.
    assert (of_demo[1][1], of_demo[2][1], of_demo[3][0]) == ("Black A 2", "White 2", "empty")
    assert of_demo[1] != mine[1]

    owner.put(1, "empty")
    assert owner.slots()[1][0] == "empty"

    # Yours wait unchanged, and are back with "Off" and with the own printer.
    owner.source("off")
    assert owner.slots() == mine
    owner.source("own")
    assert owner.slots() == mine
    owner.source("demo")
    assert owner.slots()[1][0] == "empty"

    with owner.factory.begin() as session:
        removal.remove(session, removal.preview(session).seen)

    assert owner.page()["source"] == "off"
    assert owner.slots() == mine


def test_a_drawer_that_was_open_while_the_printer_was_connected_can_still_be_saved(
    owner: Owner,
) -> None:
    opened = owner.page()["printer_id"]
    owner.connect()

    assert owner.page()["printer_id"] == opened == str(OWN_SLOTS)


# --- Prints that were logged with "Off" -----------------------------------------------------------


@pytest.fixture
def desk(owner: Owner) -> Desk:
    """Black A in slot 1 and White in slot 2 since 08:05, with the source "Off"."""
    names = {"Black": owner.spools["Black A"], "White": owner.spools["White"]}
    found = Desk(owner.client, owner.factory, names)
    found.put_in(1, "Black", "08:05")
    found.put_in(2, "White", "08:05")

    return found


@pytest.mark.parametrize("order", [("White", "Black"), ("Black", "White")])
@pytest.mark.parametrize("connects", ["never", "before the first swap", "before the undo"])
def test_c64_both_spools_of_a_print_logged_with_off_are_swapped_late(
    owner: Owner, desk: Desk, order: tuple[str, str], connects: str
) -> None:
    print_id = desk.log(desk.line("Black", "9"), desk.line("White", "6"))
    left = desk.left()
    before = desk.lines(print_id)

    if connects == "before the first swap":
        owner.connect()
        owner.reports(1, 2, 3, 4)

    new_slot = {"White": 1, "Black": 2}
    asked, moves = [], []

    for name in order:
        change = desk.put_in(new_slot[name], name, "09:00")
        [question] = change["confirmed_prints"]
        # Never 15 g, also after the first ones moved.
        assert Decimal(question["grams"]) == {"White": 9, "Black": 6}[name]
        asked.append(change)
        moves.append(desk.move(change))

    assert desk.used(print_id) == grams(Black=6, White=9)

    if connects == "before the undo":
        owner.connect()
        owner.reports(1, 2, 3, 4)

    for change, moved in reversed(list(zip(asked, moves, strict=True))):
        desk.undo(*moved["event_ids"])
        desk.undo(change["event_id"])

    assert desk.lines(print_id) == before

    assert [owner.slots()[slot][1] for slot in (1, 2)] == ["Black A", "White"]
    assert desk.left() == left


def test_a_swap_during_a_print_logged_with_off_counts_after_connecting(
    owner: Owner, desk: Desk
) -> None:
    """Entered later, so the print is asked about again: both spools may have lost filament."""
    desk.log(desk.line("Black", None))
    owner.connect()
    changed = desk.spools | {"Black C": owner.spools["Black C"]}
    desk.spools = changed
    desk.put_in(1, "Black C", "10:30")

    with owner.factory() as session:
        free = spools.free_filament(session, changed.values())

    assert free[changed["Black C"]].new_plates_g == 0


@pytest.mark.parametrize("place", ["slot", "holder", "both"])
def test_the_form_after_a_print_has_the_one_matching_spool_with_off(
    workshop: Workshop, monkeypatch: pytest.MonkeyPatch, place: str
) -> None:
    """D6, "Which lines": the plate needs black, and so does what is in slot 1."""
    monkeypatch.delenv("FILAMENTRY_CC2_ENABLED")
    get_settings.cache_clear()
    workshop.model("Clip")
    plate_id = workshop.plate("Clip", "Plate 01", "9")
    expected = {"slot": "Black A", "holder": "Black C", "both": None}[place]

    if place == "holder":
        workshop.swap(1, None, "08:10")

    if place != "slot":
        with workshop.factory.begin() as session:
            change = SlotChange(
                OWN_SLOTS, SlotKind.EXTERNAL, None, workshop.spools["Black C"], at("08:10")
            )
            spools.assign_slot(session, OWNER, change)

    response = workshop.client.post(
        "/api/v1/printer/attempts/draft-form",
        json={
            "result": "good",
            "plate_id": str(plate_id),
            "started_at": at("10:00").isoformat(),
            "ended_at": at("11:00").isoformat(),
        },
    )

    assert response.status_code == 200, response.text
    [line] = response.json()["lines"]
    assert (line["spool"] and line["spool"]["label"]) == expected


# --- The planner and the library ------------------------------------------------------------------


def test_the_planner_uses_the_own_slots_and_not_the_holder(owner: Owner) -> None:
    owner.put(1, "empty")
    owner.put(2, "spool", owner.spools["Black A"])
    owner.put(None, "spool", owner.spools["White"])

    with owner.factory() as session:
        question = ask(session, utc_now())
        order = [
            _run(spool_id, slot)
            for spool_id, slot in (
                (owner.spools["Black C"], 1),
                (owner.spools["Black A"], 2),
                (owner.spools["White"], 3),
            )
        ]
        now = SimpleNamespace(
            session=session,
            source=printer.source_state(session),
            plan=SimpleNamespace(runs=order),
        )
        steps = SlotSteps(now, order)  # type: ignore[arg-type]

    [engine_printer] = question.problem.printers
    assert engine_printer.channel_count == 4
    assert owner.spools["White"] not in {UUID(one.spool_id) for one in engine_printer.loaded}
    assert [steps.of(run.run_id, 1) for run in order] == [
        SlotStep(1),
        SlotStep(2, is_loaded=True),
        # "Check that slot 3 is empty, then load White": Unknown is not empty.
        SlotStep(3, is_unknown=True),
    ]


@pytest.mark.parametrize("source", ["off", "own"])
def test_the_plan_says_what_is_in_the_own_slots(owner: Owner, source: str) -> None:
    """With the own printer it said "Check that slot 1 is empty, then load Black A"."""
    owner.put(1, "spool", owner.spools["Black A"])
    owner.put(2, "empty")

    if source == "own":
        owner.connect()
        owner.reports(1, 2, 3, 4)

    with owner.factory() as session:
        rows = plan_views.rows_of(session, _plan(session, owner.spools))

    [first] = [row.lines for row in rows]
    assert [(line.slot, line.slot_is_loaded, line.slot_is_unknown) for line in first] == [
        (1, True, False),
        (2, False, False),
        (3, False, True),
    ]


def _plan(session: Session, spool_ids: dict[str, UUID]) -> StoredPlan:
    """One print from three slots."""
    settings = planner.get_preferences(session)
    lines = tuple(
        PlanLine(slot, spool_ids[spool], slot, None, Decimal(9), Decimal(13))
        for slot, spool in ((1, "Black A"), (2, "Black C"), (3, "White"))
    )
    run = PlanRun(uuid4(), uuid4(), None, 1, 1, is_demo=False, place=1, lines=lines)
    plan = NewPlan(
        causes=(Cause(CauseCode.FIRST_PLAN),),
        basis=PlanBasis("the basis of the test", {}),
        made_with=PlanMadeWith(settings.version, settings),
        totals=PlanTotals(plates_planned=1, plates_total=1, reserved_g=Decimal(39)),
        runs=(run,),
        is_proven=True,
        is_demo=False,
        draft_version=0,
    )

    return plan_views.not_stored(plan, None, utc_now())


def test_start_now_never_takes_an_unknown_slot_for_a_loaded_or_an_empty_one(
    owner: Owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Late in the evening the plate no longer fits in the day, which isn't what this test is about.
    noon = (utc_now() + timedelta(days=1)).replace(hour=11, minute=0)
    monkeypatch.setattr("filamentry.planner.start_now.planner_now", lambda _session: noon)

    with owner.factory.begin() as session:
        planner.load_sample_hours(session)
        _add_black_plate(session)

    def black_plate() -> dict[str, Any]:
        response = owner.client.get("/api/v1/planner/start-now", params={"limit": 50})
        assert response.status_code == 200, response.text
        view: dict[str, list[dict[str, Any]]] = response.json()
        [found] = view["fits"] + view["does_not_fit"]

        return {"reason": found.get("reason"), "spools": found["spools"]}

    not_loaded = {"reason": "spool_not_loaded", "spools": []}
    assert owner.page()["source"] == "off"
    assert owner.slots()[1] == UNKNOWN
    assert black_plate() == not_loaded

    owner.put(1, "spool", owner.spools["Black A"])
    loaded = black_plate()
    assert loaded["reason"] is None
    assert [one["label"] for one in loaded["spools"]] == ["Black A"]

    # Set to Unknown again: the spool may still be there, but nobody knows.
    owner.put(1, "unknown")
    assert black_plate() == not_loaded
    assert owner.slots()[1][:2] == ("unknown", None)

    with owner.factory() as session:
        [first, *_] = ask(session, utc_now()).slots.slots

    assert (first.channel, first.content) == (1, SlotContent.UNKNOWN)


def _add_black_plate(session: Session) -> None:
    """10 minutes and 9 g of black PETG."""
    model = library.create_model(session, OWNER, NewModel("Clip"))
    revision_id = library.add_revision(session, OWNER, NewRevision(model.part_id, "1"))
    grams = Decimal(9)
    imports.create_plate(
        session,
        OWNER,
        NewPlate(
            model_id=model.model_id,
            name="Clip",
            contents=(PlateContent(revision_id, 1),),
            channels=(ChannelRequirement(1, "PETG", "Black", None, grams),),
            total_grams=grams,
            duration_s=600,
            slicer_plate_id="1",
            provenance=Provenance.MANUAL,
        ),
    )


def _run(spool_id: UUID, slot: int) -> Any:
    line = SimpleNamespace(spool_id=spool_id, channel=1, slot=slot)

    return SimpleNamespace(run_id=uuid4(), lines=[line])


def test_c48_the_library_counts_the_own_slots(owner: Owner) -> None:
    def on_hand() -> Any:
        with owner.factory() as session:
            return Shelf(session).on_hand(for_sample=False, loaded_only=True)

    unknown = on_hand()
    assert unknown.first_unknown_slot is not None
    assert (unknown.first_unknown_slot.slot_kind, unknown.first_unknown_slot.channel) == (
        SlotKind.FEEDER,
        1,
    )
    assert len(unknown.unknown_slots) == 5

    owner.put(1, "spool", owner.spools["Black A"])

    for place in (2, 3, 4, None):
        owner.put(place, "empty")

    known = on_hand()
    assert known.unknown_slots == ()
    assert [one.ref.label for one in known.spools if one.is_loaded] == ["Black A"]


def test_an_observed_print_uses_what_was_set_before_connecting(
    owner: Owner, session_factory: sessionmaker[Session]
) -> None:
    owner.client.put(
        URL,
        json={
            "printer_id": str(OWN_SLOTS),
            "slot_kind": "feeder",
            "channel": 1,
            "content": "spool",
            "spool_id": str(owner.spools["Black A"]),
            "since": at("08:05").isoformat(),
        },
        headers=keyed(),
    )
    owner.connect()

    with session_factory.begin() as session:
        row = session.query(Printer).one()
        scene = Scene(session, row, dict(owner.spools))
        scene.end(scene.start_print("Clip", 1))
        assert scene.free("Black A").new_plates_g == Decimal(0)
        assert scene.free("White").new_plates_g == Decimal(584)
