"""Prints that run or wait for confirmation keep their spools from new plates (I114).

"Two-tone label" prints from slot 1 (Black A) and slot 2 (White); slot 3 is empty and nobody set
slot 4, as in the demo at 18:16.
"""

from collections.abc import Callable
from dataclasses import dataclass, fields, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings
from filamentry.core.signals import Provenance, SignalState
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, EstimateState
from filamentry.planner import service as planner
from filamentry.planner.contracts import (
    CannotJudgeCode,
    FilamentNeed,
    GramsSource,
    MaterialState,
    MaterialVerdict,
    ModelNeeds,
    PlannerValues,
    PlateNeed,
)
from filamentry.printer import completion, filament_use
from filamentry.printer import service as printer
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    Capability,
    CapabilitySupport,
    PrintEnd,
    PrinterStatus,
    SourceKind,
    UnsettledPrint,
)
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, NewSpool, SpoolDescription
from filamentry.spools.contracts import DemoSpool, SlotChange, SlotKind, UsageLine
from tests.demo_loaded import demo_counts_as_loaded
from tests.test_printer_support import Others

pytestmark = pytest.mark.postgres

LOADED_AT = datetime(2026, 1, 15, 8, tzinfo=UTC)
STARTED_AT = datetime(2026, 1, 15, 17, 1, tzinfo=UTC)
NOW = datetime(2026, 1, 15, 17, 16, tzinfo=UTC)
ENDED_AT = datetime(2026, 1, 15, 18, 1, tzinfo=UTC)
TARE_G = Decimal(201)

# What the demo has, without the plan.
NET_G = {
    "Black A": 192,
    "Black B": 158,
    "Black C": 176,
    "Black D": 164,
    "White": 584,
    "Orange 1": 612,
}


@dataclass
class Bench:
    """The recorded printer with the sample spools, and the label on it."""

    session: Session
    printer: Printer
    spools: dict[str, UUID]
    job: Job
    label: Attempt

    def load(self, slot: int, spool: str | None, since: datetime = LOADED_AT) -> None:
        change = SlotChange(
            self.printer.id,
            SlotKind.FEEDER,
            slot,
            None if spool is None else self.spools[spool],
            since,
            move=True,
        )
        spools.assign_slot(self.session, OWNER, change)

    def forget(self, slot: int, since: datetime) -> None:
        change = SlotChange(self.printer.id, SlotKind.FEEDER, slot, None, since)
        spools.clear_slot(self.session, OWNER, change)

    def weigh(self, spool: str, net_g: int, at: datetime) -> None:
        reading = NewReading(gross_g=TARE_G + net_g, measured_at=at)
        spools.record_reading(self.session, OWNER, self.spools[spool], reading)

    def end(self, state: AttemptState = AttemptState.SUCCEEDED) -> None:
        self.label.state = state
        self.label.ended_after = self.label.ended_by = ENDED_AT
        self.session.flush()

    def link(self, monkeypatch: pytest.MonkeyPatch, plate: Others, plate_id: UUID) -> None:
        self.label.plate_id = plate_id
        self.session.flush()
        monkeypatch.setattr(
            imports,
            "plate_requirements",
            lambda session, ids: {one: plate.plates[one] for one in ids if one in plate.plates},
        )

    def report(self) -> None:
        """What the app does by itself at every change of the print."""
        filament_use.report_open_prints(self.session)

    def held(self) -> dict[str, bool]:
        """The spools that the label keeps, and for each whether that is certain."""
        names = {spool_id: name for name, spool_id in self.spools.items()}
        [label] = printer.unsettled_prints(self.session)

        return {
            names[one.spool_id]: one.is_certain
            for filament in label.filaments
            for one in filament.spools
        }

    def the_label(self) -> UnsettledPrint:
        [label] = printer.unsettled_prints(self.session)

        return label

    def asks(
        self,
        grams: str,
        colour: str = "Black",
        material: str = "PETG",
        *,
        loaded_only: bool = False,
    ) -> MaterialVerdict:
        """Whether one plate of a sample model fits."""
        need = FilamentNeed(1, material, colour, None, Decimal(grams))
        self.report()
        plate = PlateNeed(None, False, (), (need,), GramsSource.ENTERED, None)
        needs = ModelNeeds(uuid4(), True, True, (plate,))
        [verdict] = planner.check_needs(self.session, [needs], loaded_only=loaded_only)

        return verdict


def add_sample_spool(session: Session, name: str, net_g: int | None, material: str) -> UUID:
    reading = None

    if net_g is not None:
        reading = NewReading(gross_g=TARE_G + net_g, tare_g=TARE_G, measured_at=LOADED_AT)

    colour = name.split()[0]
    description = SpoolDescription(label=name, material=material, colour_name=colour)

    return spools.add_spool(
        session,
        OWNER,
        NewSpool(description=description, reading=reading),
        demo=DemoSpool(f"{colour[0]}-{len(name)}{ord(name[-1])}", LOADED_AT),
    )


def signal(value: object, at: datetime = NOW) -> dict[str, object]:
    return {"value": value, "observed_at": at.isoformat(), "reported": SignalState.FRESH}


@pytest.fixture
def bench(session: Session, monkeypatch: pytest.MonkeyPatch) -> Bench:
    monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
    demo_counts_as_loaded(monkeypatch)
    get_settings.cache_clear()
    recorded = Printer(
        key="replay-bench",
        provider="replay",
        display_name="Recorded printer",
        simulated=True,
        has_recording_clock=True,
        verified_hardware=False,
        capabilities=dict.fromkeys(Capability, CapabilitySupport.SUPPORTED),
        clock_at=NOW,
        clock_wall_at=utc_now(),
        last_observed_at=NOW,
        provider_state={},
        diagnostics=[],
        signals={
            "status": signal(PrinterStatus.PRINTING),
            "channels": signal([{"channel": number} for number in (1, 2, 3, 4)]),
        },
    )
    session.add(recorded)
    session.flush()
    job = Job(
        printer_id=recorded.id,
        external_id="label",
        occurrence=1,
        label="Two-tone label",
        channels=[1, 2],
        first_seen_at=STARTED_AT,
        last_seen_at=NOW,
        last_state=PrinterStatus.PRINTING,
    )
    session.add(job)
    session.flush()
    label = Attempt(
        printer_id=recorded.id,
        observed_job_id=job.id,
        origin=AttemptOrigin.OBSERVED,
        state=AttemptState.RUNNING,
        label="Two-tone label",
        simulated=True,
        started_at=STARTED_AT,
        usage_lines=[],
    )
    session.add(label)
    session.flush()
    stock = {
        name: add_sample_spool(session, name, net_g, "PLA" if name == "Orange 1" else "PETG")
        for name, net_g in NET_G.items()
    }
    stock["Sage 1"] = add_sample_spool(session, "Sage 1", None, "PLA")
    made = Bench(session, recorded, stock, job, label)
    made.load(1, "Black A")
    made.load(2, "White")
    made.load(3, None)

    return made


# --- Without a linked estimate ------------------------------------------------------------------


def test_a_running_print_holds_the_spools_of_its_slots(bench: Bench) -> None:
    label = bench.the_label()

    assert (label.name, label.end, label.is_demo) == ("Two-tone label", PrintEnd.RUNNING, True)
    assert [filament.channel for filament in label.filaments] == [1, 2]
    assert bench.held() == {"Black A": True, "White": True}


def test_what_is_on_a_spool_in_use_counts_for_nothing(bench: Bench) -> None:
    # 189 g with its spare: more than Black C has, and less than Black A had.
    verdict = bench.asks("172")
    assert verdict.reason is not None and verdict.reason.spool is not None

    assert verdict.reason.code is CannotJudgeCode.SPOOL_IN_USE
    assert verdict.reason.spool.label == "Black A"
    assert verdict.reason.print is not None
    assert verdict.reason.print.end is PrintEnd.RUNNING
    # More than it can have had left, so that the print runs makes no difference.
    assert bench.asks("180").state is MaterialState.DOES_NOT_FIT
    assert bench.asks("12.7").state is MaterialState.FITS


@pytest.mark.parametrize(
    "change",
    [
        lambda one: one.signals["status"].update(value=PrinterStatus.PAUSED),
        lambda one: one.signals["status"].update(value=PrinterStatus.PREPARING),
        lambda one: one.signals["status"].update(observed_at=STARTED_AT.isoformat()),
    ],
)
def test_c41_without_a_sure_status_it_counts_as_still_printing(
    bench: Bench, change: Callable[[Printer], None]
) -> None:
    change(bench.printer)

    assert bench.the_label().end is PrintEnd.NOT_KNOWN
    assert bench.held() == {"Black A": True, "White": True}


def test_c10_weighing_while_it_prints_frees_nothing(bench: Bench) -> None:
    bench.weigh("Black A", 191, NOW)

    assert bench.asks("172").state is MaterialState.CANNOT_JUDGE


def test_c10_weighing_after_the_end_frees_that_spool_only(bench: Bench) -> None:
    bench.end()
    waiting = bench.asks("172").reason
    assert waiting is not None and waiting.print is not None
    assert waiting.print.end is PrintEnd.ENDED

    bench.weigh("Black A", 191, ENDED_AT + timedelta(minutes=1))

    left = bench.asks("172").least_left
    assert left is not None
    assert (left.spool.label, left.free_g, left.left_g) == ("Black A", Decimal(191), Decimal(2))
    assert bench.asks("100", "White").state is MaterialState.CANNOT_JUDGE


def test_a_confirmed_print_holds_nothing(bench: Bench) -> None:
    bench.end()
    bench.label.usage_confirmed = True
    bench.label.settlement_complete = True
    bench.session.flush()

    assert printer.unsettled_prints(bench.session) == []


def test_dont_know_yet_keeps_its_spool_until_it_is_weighed(bench: Bench) -> None:
    bench.end()
    lines = (
        UsageLine(bench.spools["Black A"], 1, None, Provenance.MANUAL),
        UsageLine(bench.spools["White"], 2, Decimal(3), Provenance.MANUAL),
    )
    completion.confirm(
        bench.session, OWNER, bench.label, completion.Confirmation(lines=lines), "confirmed"
    )

    assert bench.held() == {"Black A": True}
    assert bench.asks("172").state is MaterialState.CANNOT_JUDGE

    bench.weigh("Black A", 191, ENDED_AT + timedelta(minutes=1))
    assert bench.asks("172").state is MaterialState.FITS


def _line(channel: int, spool_id: UUID | None, grams: str | None) -> dict[str, object]:
    return {
        "spool_id": None if spool_id is None else str(spool_id),
        "channel": channel,
        "grams": grams,
        "provenance": "manual",
        "after_weigh_in_g": None,
    }


def test_nothing_on_an_unknown_spool_settles_that_line(bench: Bench) -> None:
    bench.end()
    bench.label.usage_confirmed = True
    bench.label.usage_lines = [_line(1, bench.spools["Black A"], "9"), _line(2, None, "0")]
    bench.session.flush()

    assert bench.the_label().filaments == ()


# --- With a linked estimate ---------------------------------------------------------------------


@pytest.fixture
def black_plate(bench: Bench, monkeypatch: pytest.MonkeyPatch) -> UUID:
    """The label is linked to a plate of 9 g of black PETG, printed from slot 1."""
    made_up = Others()
    plate_id = made_up.add_plate((uuid4(), 1), grams=("9",))
    made_up.plates[plate_id] = replace(
        made_up.plates[plate_id],
        channels=(ChannelRequirement(1, "PETG", "Black", None, Decimal(9)),),
    )
    bench.job.channels = [1]
    bench.link(monkeypatch, made_up, plate_id)
    _set_estimate(monkeypatch, plate_id, EstimateState.CURRENT)

    return plate_id


def _set_estimate(
    monkeypatch: pytest.MonkeyPatch, plate_id: UUID, state: EstimateState | None
) -> None:
    monkeypatch.setattr(imports, "states_of_known_grams", lambda session, ids: {plate_id: state})


def test_c10_only_the_linked_estimate_is_held(bench: Bench, black_plate: UUID) -> None:
    """9 g is held as 13 g, so 179 g of Black A is free."""
    left = bench.asks("162").least_left
    assert left is not None
    assert (left.spool.label, left.free_g) == ("Black A", Decimal(179))

    shortfall = bench.asks("172").shortfall
    assert shortfall is not None and shortfall.spool is not None
    assert (shortfall.spool.label, shortfall.short_g) == ("Black A", Decimal(10))


@pytest.mark.xfail(strict=True, reason="I476: modules.py doesn't connect SpareAsked yet")
def test_i476_the_linked_estimate_is_held_by_the_settings_of_the_owner(
    bench: Bench, black_plate: UUID
) -> None:
    """9 g with 50 % and 10 g more is 24 g, so 168 g of Black A is free."""
    now = planner.get_preferences(bench.session)
    values = {one.name: getattr(now, one.name) for one in fields(PlannerValues)}
    wanted = PlannerValues(**{**values, "extra_percent": Decimal(50), "extra_g": Decimal(10)})
    planner.save_preferences(bench.session, OWNER, wanted, version=now.version)

    bench.report()
    black_a = bench.spools["Black A"]
    free = spools.free_filament(bench.session, [black_a])[black_a]

    assert (free.reserved_g, free.new_plates_g) == (Decimal(24), Decimal(168))


@pytest.mark.parametrize("state", [EstimateState.OLD, EstimateState.NOT_CONFIRMED, None])
def test_an_estimate_that_does_not_count_holds_the_whole_spool(
    bench: Bench,
    black_plate: UUID,
    monkeypatch: pytest.MonkeyPatch,
    state: EstimateState | None,
) -> None:
    _set_estimate(monkeypatch, black_plate, state)

    assert bench.asks("172").state is MaterialState.CANNOT_JUDGE


def test_an_estimate_for_another_filament_holds_the_whole_spool(
    bench: Bench, black_plate: UUID
) -> None:
    bench.load(1, "White", LOADED_AT + timedelta(minutes=1))

    [filament] = bench.the_label().filaments

    assert bench.held() == {"White": True}
    assert filament.estimate_g is None


def test_the_filament_of_a_slot_is_found_by_its_kind_and_not_by_its_number(
    bench: Bench, black_plate: UUID
) -> None:
    """The owner put filament 1 of the slicer in slot 3."""
    bench.load(3, "Black C", LOADED_AT + timedelta(minutes=1))
    bench.job.channels = [3]

    [filament] = bench.the_label().filaments

    assert bench.held() == {"Black C": True}
    assert (filament.channel, filament.estimate_g) == (3, Decimal(9))


# --- An unknown or changed slot -----------------------------------------------------------------


def test_i364_a_print_from_an_unknown_slot_may_use_every_spool_that_is_not_elsewhere(
    bench: Bench,
) -> None:
    bench.job.channels = [4]

    assert bench.held() == dict.fromkeys(
        ["Black B", "Black C", "Black D", "Orange 1", "Sage 1"], False
    )

    bench.end()
    bench.weigh("Black D", 160, ENDED_AT + timedelta(minutes=1))

    # Weighed after the print, so it is free again. The others wait.
    left = bench.asks("100").least_left
    assert left is not None and left.spool.label == "Black D"


def test_i364_a_linked_plate_leaves_out_what_does_not_match(
    bench: Bench, black_plate: UUID
) -> None:
    bench.job.channels = None
    bench.printer.signals = {**bench.printer.signals, "channels": signal([])}
    bench.forget(1, LOADED_AT)

    assert bench.held() == dict.fromkeys(["Black A", "Black B", "Black C", "Black D"], False)
    assert bench.the_label().filaments[0].estimate_g is None


def test_the_number_of_a_filament_on_the_plate_is_never_taken_as_a_slot(
    bench: Bench, black_plate: UUID
) -> None:
    """A printer that never names the slots of a print: black is filament 1, and is in slot 3."""
    bench.job.channels = None
    bench.load(1, "Orange 1", LOADED_AT + timedelta(minutes=1))
    bench.load(3, "Black A", LOADED_AT + timedelta(minutes=1))

    [filament] = bench.the_label().filaments

    assert bench.held() == dict.fromkeys(["Black A", "Black B", "Black C", "Black D"], False)
    assert (filament.channel, filament.estimate_g) == (None, None)
    assert bench.asks("18", "Orange", "PLA").state is MaterialState.FITS
    assert bench.asks("100").state is MaterialState.CANNOT_JUDGE


def test_when_the_slot_is_not_known_either_every_spool_may_be_the_one(bench: Bench) -> None:
    bench.job.channels = None

    assert bench.held() == dict.fromkeys(bench.spools, False)


def test_until_it_is_stored_the_slots_come_from_what_the_printer_shows(bench: Bench) -> None:
    bench.job.channels = None
    shown = {"external_id": "label", "label": "Two-tone label", "channels": [1]}
    bench.printer.signals = {**bench.printer.signals, "job": signal(shown)}

    assert bench.held() == {"Black A": True}


def test_a_spool_that_is_changed_during_the_print_makes_two(
    bench: Bench, black_plate: UUID
) -> None:
    bench.load(1, "Black C", STARTED_AT + timedelta(minutes=9))

    [filament] = bench.the_label().filaments

    assert bench.held() == {"Black A": True, "Black C": True}
    # Nobody knows how the grams are divided.
    assert filament.estimate_g is None
    assert bench.asks("165").state is MaterialState.CANNOT_JUDGE


def test_after_i_dont_know_the_old_spool_stays_held_beside_what_it_may_be(bench: Bench) -> None:
    bench.forget(1, STARTED_AT + timedelta(minutes=9))
    held = bench.held()

    assert held["Black A"] and held["White"]
    assert {name for name, is_certain in held.items() if not is_certain} == {
        "Black B",
        "Black C",
        "Black D",
        "Orange 1",
        "Sage 1",
    }


# --- Whose print it is --------------------------------------------------------------------------


def test_a_demo_print_never_holds_a_spool_of_the_owner(bench: Bench) -> None:
    description = SpoolDescription(label="Own black", material="PETG", colour_name="Black")
    own = spools.add_spool(bench.session, OWNER, NewSpool(description=description))
    bench.spools["Own black"] = own
    bench.job.channels = [4]

    assert "Own black" not in bench.held()


def test_a_print_logged_by_hand_without_a_printer_may_have_used_any_own_spool(
    bench: Bench,
) -> None:
    bench.session.delete(bench.label)
    description = SpoolDescription(label="Own black", material="PETG", colour_name="Black")
    own = spools.add_spool(bench.session, OWNER, NewSpool(description=description))
    logged = Attempt(
        origin=AttemptOrigin.MANUAL, state=AttemptState.SUCCEEDED, label="Hook", usage_lines=[]
    )
    bench.session.add(logged)
    bench.session.flush()

    [unsettled] = printer.unsettled_prints(bench.session)

    assert [one.spool_id for one in unsettled.filaments[0].spools] == [own]
    # It was logged with a result, so it had ended by then.
    assert unsettled.ended_by == logged.created_at


def test_imported_history_holds_nothing(bench: Bench) -> None:
    bench.label.origin = AttemptOrigin.IMPORTED
    bench.end()

    assert printer.unsettled_prints(bench.session) == []


# --- The source and what is in the printer ------------------------------------------------------


def test_the_source_state_is_that_of_the_recording(bench: Bench) -> None:
    source = printer.source_state(bench.session)

    assert (source.kind, source.printer_id) == (SourceKind.DEMO, bench.printer.id)
    assert (source.now, source.channels) == (NOW, (1, 2, 3, 4))


@pytest.mark.parametrize(
    ("reported", "is_unknown"),
    [
        ({"channels": signal([{"channel": 1}])}, False),
        ({"channels": signal([])}, False),
        ({}, True),
        # The report couldn't be read so far.
        (
            {"channels": {"value": None, "observed_at": None, "reported": "unavailable"}},
            True,
        ),
        (
            {"channels": {"value": None, "observed_at": None, "reported": "unsupported"}},
            False,
        ),
    ],
)
def test_a_printer_that_never_reported_its_slots_says_so(
    bench: Bench, reported: dict[str, object], is_unknown: bool
) -> None:
    bench.printer.signals = {"status": bench.printer.signals["status"], **reported}

    assert printer.source_state(bench.session).has_unreported_slots is is_unknown


def test_what_the_owner_filled_in_counts_before_the_printer_reports_its_slots(
    bench: Bench,
) -> None:
    bench.session.delete(bench.label)
    bench.printer.signals = {"status": bench.printer.signals["status"]}
    bench.session.flush()
    places = spools.slot_states(bench.session, bench.printer.id, channels=())

    assert [(one.channel, one.spool_id) for one in places.slots] == [
        (1, bench.spools["Black A"]),
        (2, bench.spools["White"]),
        (3, None),
    ]
    assert bench.asks("100", "White", loaded_only=True).state is MaterialState.FITS

    # Orange 1 can be in a slot that the printer didn't name yet.
    reason = bench.asks("18", "Orange", "PLA", loaded_only=True).reason
    assert reason is not None and reason.code is CannotJudgeCode.SLOT_UNKNOWN


def test_a_sample_model_uses_no_sample_spool_once_the_source_is_off(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert bench.asks("12.7").state is MaterialState.FITS

    monkeypatch.delenv("FILAMENTRY_REPLAY_URL")
    get_settings.cache_clear()

    assert bench.asks("12.7").state is MaterialState.DOES_NOT_FIT
    assert printer.source_state(bench.session).printer_id is None
