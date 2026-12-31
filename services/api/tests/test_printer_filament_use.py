"""What ``printer`` tells ``spools`` about its prints, at every change of a print (G2, I114)."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.alerts import inbox
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory
from filamentry.core.errors import ConflictError
from filamentry.core.signals import Provenance, SignalState
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, EstimateState
from filamentry.printer import attempts, completion, filament_use, matching, merging, tracking
from filamentry.printer import service as printer
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import (
    AttemptState,
    ObservedChannel,
    OwnerResult,
    PrinterObservation,
    PrinterStatus,
)
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.printer.observer import Observation
from filamentry.spools import service as spools
from filamentry.spools.administration import (
    NewReading,
    NewSpool,
    SpoolDescription,
    WeighedWhen,
)
from filamentry.spools.contracts import DemoSpool, SlotChange, SlotKind, UsageLine
from filamentry.spools.free_filament_types import HeldAs
from filamentry.spools.print_contracts import PrintReport
from tests.filament_scene import Scene, at, empty_scene, enclosure_scene
from tests.test_alerts_support import signal
from tests.test_printer_support import (
    Others,
    look,
    printer_settings,
    reading,
    replay_requests,
)

__all__ = ["printer_settings", "replay_requests"]

pytestmark = pytest.mark.postgres

BLACK = ChannelRequirement(1, "PETG", "Black", None, Decimal("21.54"))
WHITE = ChannelRequirement(2, "PETG", "White", None, Decimal(6))


@pytest.fixture
def scene(session: Session) -> Scene:
    return enclosure_scene(session)


@pytest.fixture
def reports(monkeypatch: pytest.MonkeyPatch) -> list[PrintReport]:
    """Every report, which is still handed on."""
    sent: list[PrintReport] = []
    real = spools.report_print

    def keep(session: Session, report: PrintReport) -> bool:
        sent.append(report)

        return real(session, report)

    monkeypatch.setattr(spools, "report_print", keep)

    return sent


def plate_of(
    monkeypatch: pytest.MonkeyPatch,
    *needed: ChannelRequirement,
    state: EstimateState = EstimateState.CURRENT,
) -> UUID:
    made_up = Others()
    plate_id = made_up.add_plate(grams=("1",))
    plate = replace(made_up.plates[plate_id], channels=needed, contents=(), contents_known=False)
    monkeypatch.setattr(
        imports, "plate_requirements", lambda session, ids: {plate_id: plate} if ids else {}
    )
    monkeypatch.setattr(imports, "states_of_known_grams", lambda session, ids: {plate_id: state})

    return plate_id


def held(scene: Scene, spool: str) -> list[tuple[HeldAs, Decimal | None]]:
    """What prints hold, without the plan."""
    return [
        (hold.held_as, hold.grams) for hold in scene.free(spool).holds if hold.print_id is not None
    ]


def amounts(scene: Scene, spool: str) -> tuple[object, ...]:
    """On the spool, whether that is "at most", reserved, and what new plates can get."""
    free = scene.free(spool)

    return free.net_g, free.is_upper_bound, free.reserved_g, free.new_plates_g


# --- Every change of a print ----------------------------------------------------------------------


def test_a_print_outside_the_plan_holds_its_spools_from_start_to_confirmation(
    scene: Scene,
) -> None:
    label = scene.start_print("Two-tone label", 1, 2)

    assert scene.free("Black A").new_plates_g == 0
    assert scene.free("Black A").free_g == 18
    assert scene.free("White").new_plates_g == 0
    assert scene.free("Black B").new_plates_g == 8

    scene.end(label)
    assert scene.free("Black A").new_plates_g == 0

    scene.confirm(label, {"Black A": "9", "White": "3"})
    assert amounts(scene, "Black A") == (183, False, 174, 9)
    assert amounts(scene, "White") == (581, False, 565, 16)


@pytest.mark.parametrize("state", [AttemptState.SUCCEEDED, AttemptState.FAILED])
def test_logging_by_hand_reports_the_print(
    scene: Scene, reports: list[PrintReport], state: AttemptState
) -> None:
    logged = attempts.log(
        scene.session, OWNER, NewAttempt(state, name="Cable clip", ended_at=at("19:35"))
    )

    last = reports[-1]
    assert (last.attempt_id, last.has_ended, last.result) == (logged.id, True, state)
    assert last.times.started_at is None and last.times.ended_by == at("19:35")
    # 30 December: "A print logged by hand without a spool holds NO spool."
    assert scene.free("Black B").new_plates_g == 8


def test_imported_history_is_never_reported(scene: Scene, reports: list[PrintReport]) -> None:
    attempts.log(
        scene.session,
        OWNER,
        NewAttempt(AttemptState.SUCCEEDED, name="Old print", imported=True),
    )

    assert reports == []


def test_linking_a_plate_holds_its_estimate_and_unlinking_the_whole_spool(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    test_print = scene.start_print("Second test", 1)
    plate_id = plate_of(monkeypatch, BLACK)

    matching.apply_match(
        scene.session, OWNER, test_print, plate_id=plate_id, method=matching.BY_OWNER
    )

    # D4, criterion 31.
    assert held(scene, "Black A") == [(HeldAs.LINKED_ESTIMATE, Decimal(27))]
    assert amounts(scene, "Black A") == (192, False, 201, 0)
    assert scene.free("Black A").short_g == 9

    matching.undo_match(scene.session, OWNER, test_print)
    assert held(scene, "Black A") == [(HeldAs.WHOLE_SPOOL, None)]


def test_a_merged_record_holds_nothing_and_the_other_goes_on(
    scene: Scene, reports: list[PrintReport]
) -> None:
    observed = scene.start_print("Test clip", 1)
    logged = attempts.log(
        scene.session,
        OWNER,
        NewAttempt(AttemptState.RUNNING, name="Test clip", started_at=at("18:01")),
    )
    # 30 December: "A print logged by hand without a spool holds NO spool."
    assert scene.free("Black B").new_plates_g == 8

    merging.merge(scene.session, OWNER, observed.id, logged.id, observed.version)

    assert [one.removed for one in reports if one.attempt_id == logged.id][-1]
    assert scene.free("Black B").new_plates_g == 8
    assert scene.free("Black A").new_plates_g == 0


def test_both_records_of_what_may_be_one_print_wait_for_the_answer(
    scene: Scene, reports: list[PrintReport]
) -> None:
    observed = scene.end(scene.start_print("Test clip", 1))
    assert not reports[-1].same_print_open

    logged = attempts.log(
        scene.session,
        OWNER,
        NewAttempt(
            AttemptState.SUCCEEDED,
            name="Clip",
            started_at=at("18:05"),
            ended_at=at("18:30"),
        ),
    )

    last = {one.attempt_id: one.same_print_open for one in reports}
    assert last == {observed.id: True, logged.id: True}


def test_the_print_is_told_before_its_planned_run_and_the_reservation_is_its_hold(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    plate_id = plate_of(monkeypatch, BLACK)
    first_test = scene.start_print("Plate 01", 1)

    matching.apply_match(
        scene.session,
        OWNER,
        first_test,
        plate_id=plate_id,
        method=matching.BY_OWNER,
        planned_run_id=scene.runs["Plate 01"],
    )

    assert held(scene, "Black A") == [(HeldAs.RESERVATION, Decimal(27))]
    assert amounts(scene, "Black A") == (192, False, 174, 18)


# --- Demo prints ----------------------------------------------------------------------------------


def test_a_demo_print_can_fill_a_sample_plate_but_never_one_of_the_owner(session: Session) -> None:
    demo = enclosure_scene(session, is_demo=True)
    label = demo.start_print("Plate 01", 1)

    matching.link_run(session, label, demo.runs["Plate 01"])
    assert label.planned_run_id == demo.runs["Plate 01"]

    demo.end(label)
    demo.confirm(label, {"Black A": "9"})
    assert demo.free("Black A").net_g == 183

    own = demo.add("Own black", 500, is_sample=False)
    other = demo.start_print("Label again", 1, started="19:00", seen="19:10")
    demo.end(other, "19:30")

    with pytest.raises(ConflictError) as refused:
        demo.confirm(other, {"Own black": "9"})

    assert refused.value.code == "demo_print_own_spool"
    assert spools.free_filament(session, [own])[own].net_g == 500


# --- Its filaments ----------------------------------------------------------------------------


def test_the_estimate_goes_to_the_slot_with_that_filament(
    scene: Scene, monkeypatch: pytest.MonkeyPatch, reports: list[PrintReport]
) -> None:
    """The slicer calls black filament 1 and white 2, and the owner put them the other way."""
    swapped = [replace(WHITE, channel=1), replace(BLACK, channel=2)]

    scene.start_print("Label", 1, 2, plate_id=plate_of(monkeypatch, *swapped))

    assert [(use.channel, use.colour_name, use.estimate_g) for use in reports[-1].uses] == [
        (1, "Black", Decimal("21.54")),
        (2, "White", Decimal(6)),
    ]


@pytest.mark.parametrize("state", [EstimateState.OLD, EstimateState.NOT_CONFIRMED])
def test_an_estimate_that_does_not_count_is_never_told(
    scene: Scene,
    monkeypatch: pytest.MonkeyPatch,
    reports: list[PrintReport],
    state: EstimateState,
) -> None:
    scene.start_print("Label", 1, plate_id=plate_of(monkeypatch, BLACK, state=state))

    [use] = reports[-1].uses
    assert (use.colour_name, use.estimate_g) == ("Black", None)
    assert scene.free("Black A").new_plates_g == 0


def test_an_estimate_of_another_filament_than_the_one_in_the_slot_is_not_told(
    scene: Scene, monkeypatch: pytest.MonkeyPatch, reports: list[PrintReport]
) -> None:
    scene.start_print("Label", 2, plate_id=plate_of(monkeypatch, BLACK))

    assert [use.estimate_g for use in reports[-1].uses] == [None]
    assert scene.free("White").new_plates_g == 0


def test_two_filaments_of_the_same_kind_leave_open_which_estimate_is_whose(
    scene: Scene, monkeypatch: pytest.MonkeyPatch, reports: list[PrintReport]
) -> None:
    scene.load(3, "Black B", "08:06")
    plate_id = plate_of(monkeypatch, BLACK, replace(BLACK, channel=2, grams=Decimal(5)))

    scene.start_print("Two blacks", 1, 3, plate_id=plate_id)

    assert [(use.colour_name, use.estimate_g) for use in reports[-1].uses] == [
        ("Black", None),
        ("Black", None),
    ]


def test_without_slots_each_filament_of_the_plate_comes_from_an_unknown_one(
    scene: Scene, monkeypatch: pytest.MonkeyPatch, reports: list[PrintReport]
) -> None:
    scene.start_print("Label", plate_id=plate_of(monkeypatch, BLACK))

    assert [(use.slot_kind, use.channel) for use in reports[-1].uses] == [(None, None)]
    assert scene.free("Black B").new_plates_g == 0
    assert scene.free("White").new_plates_g == 19


def test_an_estimate_that_becomes_old_while_the_print_waits_is_noticed_within_a_minute(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    with session_factory.begin() as session:
        scene = enclosure_scene(session)
        scene.start_print("Label", 1, plate_id=plate_of(monkeypatch, BLACK))
        assert held(scene, "Black A") == [(HeldAs.LINKED_ESTIMATE, Decimal(27))]
        black_a = scene.spools["Black A"]

    monkeypatch.setattr(
        imports, "states_of_known_grams", lambda session, ids: dict.fromkeys(ids, EstimateState.OLD)
    )
    filament_use.report_every_minute(session_factory)

    with session_factory() as session:
        assert spools.free_filament(session, [black_a])[black_a].new_plates_g == 0


def test_one_print_that_is_refused_does_not_stop_the_others(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    with session_factory.begin() as session:
        scene = enclosure_scene(session)
        first = scene.start_print("First", 1).id
        logged = attempts.log(session, OWNER, NewAttempt(AttemptState.SUCCEEDED, name="Second")).id

    asked: list[UUID] = []

    def refuse_first(session: Session, report: PrintReport) -> bool:
        asked.append(report.attempt_id)

        if report.attempt_id == first:
            raise ConflictError("Refused.", code="refused")

        return False

    monkeypatch.setattr(spools, "report_print", refuse_first)
    filament_use.report_every_minute(session_factory)
    assert set(asked) == {first, logged}

    asked.clear()

    with session_factory.begin() as session:
        printer.report_open_prints(session)

    assert set(asked) == {first, logged}


def test_the_recorded_label_takes_its_grams_off_the_sample_spools(
    session_factory: sessionmaker[Session],
    replay_requests: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """I416: through the real recording. Black A holds 192 g and White 584 g."""
    loop = Observation()
    loop.run(session_factory)

    with session_factory.begin() as session:
        recorded = session.scalars(select(Printer).where(Printer.has_recording_clock)).one()
        loaded_at = recorded.last_observed_at
        assert loaded_at is not None
        stock = {}

        for channel, (name, net_g) in enumerate({"Black A": 192, "White": 584}.items(), start=1):
            weighed = NewReading(
                gross_g=net_g + Decimal(200), tare_g=Decimal(200), measured_at=loaded_at
            )
            stock[name] = spools.add_spool(
                session,
                OWNER,
                NewSpool(SpoolDescription(name, "PETG", colour_name=name.split()[0]), weighed),
                demo=DemoSpool(f"{name[0]}-0{channel}", loaded_at),
            )
            spools.assign_slot(
                session,
                OWNER,
                SlotChange(recorded.id, SlotKind.FEEDER, channel, stock[name], loaded_at),
            )

    for _ in range(12):
        loop.run(session_factory)

    with session_factory.begin() as session:
        label = session.scalars(
            select(Attempt).where(Attempt.label.contains("label"), Attempt.simulated)
        ).first()
        assert label is not None and label.state != AttemptState.RUNNING
        free = spools.free_filament(session, stock.values())
        assert [free[one].new_plates_g for one in stock.values()] == [0, 0]

        lines = tuple(
            UsageLine(stock[name], channel, Decimal(grams), Provenance.MANUAL)
            for channel, (name, grams) in enumerate({"Black A": 9, "White": 3}.items(), start=1)
        )
        form = completion.Confirmation(result=OwnerResult.GOOD, lines=lines)
        completion.confirm(session, OWNER, label, form, "label")
        free = spools.free_filament(session, stock.values())
        assert [free[one].net_g for one in stock.values()] == [183, 581]


# --- From what the printer shows ------------------------------------------------------------------


def _look(
    seconds: int, status: PrinterStatus = PrinterStatus.PRINTING, *channels: int, progress: float
) -> PrinterObservation:
    seen = look(seconds, status, progress=progress)
    job = None if seen.job is None else seen.job.model_copy(update={"channels": channels})
    there = tuple(ObservedChannel(channel=one, condition="loaded") for one in (1, 2, 3, 4))

    return seen.model_copy(
        update={
            "job": job,
            "channels": reading(there, seen.observed_at),
            "observed_at": at("18:01") + timedelta(seconds=seconds),
        }
    )


def _track(scene: Scene, seen: PrinterObservation, *, after_s: int = 5) -> Attempt | None:
    return tracking.track(
        scene.session,
        scene.printer,
        seen,
        had_contact=True,
        last_look_at=seen.observed_at - timedelta(seconds=after_s),
    )


def test_a_print_that_was_joined_late_has_an_unknown_start(
    scene: Scene, reports: list[PrintReport]
) -> None:
    _track(scene, _look(0, PrinterStatus.PRINTING, 1, progress=40))

    first = reports[-1]
    assert (first.times.started_at, first.running_seen_at) == (None, at("18:01"))


def test_the_slots_of_a_print_are_kept_when_another_one_stands_there(scene: Scene) -> None:
    _track(scene, _look(0, PrinterStatus.PRINTING, 1, progress=0))
    _track(scene, _look(60, PrinterStatus.FINISHED, 1, progress=100))

    [ended] = scene.session.scalars(select(Attempt)).all()
    scene.printer.signals = {}
    scene.tell(ended)

    assert scene.free("Black A").new_plates_g == 0
    assert scene.free("Black B").new_plates_g == 8


def test_a_slot_that_the_printer_goes_on_from_by_itself_joins_the_print(scene: Scene) -> None:
    scene.load(3, "Black B", "08:06")
    _track(scene, _look(0, PrinterStatus.PRINTING, 1, progress=0))
    assert scene.free("Black B").new_plates_g == 8

    _track(scene, _look(5, PrinterStatus.PRINTING, 3, progress=5))
    assert scene.free("Black A").new_plates_g == scene.free("Black B").new_plates_g == 0


def test_only_a_look_with_news_reports_the_print(scene: Scene, reports: list[PrintReport]) -> None:
    _track(scene, _look(0, PrinterStatus.PRINTING, 1, progress=0))
    reports.clear()

    _track(scene, _look(5, PrinterStatus.PRINTING, 1, progress=1))
    assert reports == []

    # The status was away for five minutes.
    _track(scene, _look(305, PrinterStatus.PRINTING, 1, progress=9), after_s=300)
    assert [one.running_seen_at for one in reports] == [at("18:01") + timedelta(seconds=305)]


def test_after_it_ended_is_refuted_by_a_print_that_goes_on(scene: Scene) -> None:
    """D4, criterion 39: the answer frees the spool until the printer shows it printing again."""
    label = scene.start_print("Two-tone label", 1, 2, seen="18:21")
    spools.record_reading(
        scene.session,
        OWNER,
        scene.spools["Black A"],
        NewReading(
            gross_g=Decimal(388),
            measured_at=at("18:30"),
            when=WeighedWhen.AFTER_END,
            during_attempt_id=label.id,
        ),
    )
    assert amounts(scene, "Black A") == (188, False, 174, 14)

    job = scene.session.get_one(Job, label.observed_job_id)
    job.last_seen_at = at("18:52")
    scene.tell(label)

    assert amounts(scene, "Black A") == (188, True, 174, 0)
    assert scene.free("White").new_plates_g == 0


def test_fewer_slots_of_an_own_printer_only_end_those_beyond_the_owners_four(scene: Scene) -> None:
    """D4, "Your own slots"."""
    scene.load(5, "Black B")
    seen = _look(600, PrinterStatus.IDLE, progress=0)
    one_slot = (ObservedChannel(channel=1, condition="loaded"),)
    _track(scene, seen.model_copy(update={"channels": reading(one_slot, seen.observed_at)}))

    in_slots = {
        slot.channel: slot.spool_id
        for slot in spools.slots_at(scene.session, scene.slots_id, seen.observed_at)
    }
    assert in_slots == {1: scene.spools["Black A"], 2: scene.spools["White"], 3: None}
    assert scene.free("Black B").net_g == 158


def test_a_look_that_reports_a_print_leaves_missing_slots_to_the_next_one(session: Session) -> None:
    """Slots are locked before spools, and the report of the print can have locked those."""
    scene = enclosure_scene(session, is_demo=True)

    def look_with_one_slot(seconds: int, *, after_s: int) -> int:
        seen = _look(seconds, PrinterStatus.PRINTING, 1, progress=9)
        one_slot = (ObservedChannel(channel=1, condition="loaded"),)
        seen = seen.model_copy(update={"channels": reading(one_slot, seen.observed_at)})
        _track(scene, seen, after_s=after_s)
        loaded = spools.slots_at(scene.session, scene.slots_id, seen.observed_at)

        return len([slot for slot in loaded if slot.spool_id is not None])

    _track(scene, _look(0, PrinterStatus.PRINTING, 1, progress=0))

    # The status was away for five minutes, so this look tells about the print.
    assert look_with_one_slot(305, after_s=300) == 2
    assert look_with_one_slot(310, after_s=5) == 1


@pytest.mark.parametrize("state", [SignalState.UNAVAILABLE, SignalState.UNSUPPORTED])
def test_slots_that_cannot_be_read_end_nothing(scene: Scene, state: SignalState) -> None:
    seen = _look(600, PrinterStatus.IDLE, progress=0)
    _track(scene, seen.model_copy(update={"channels": reading(None, seen.observed_at, state)}))

    assert len(spools.slot_states(scene.session, scene.slots_id).slots) == 3


# --- What the camera thinks -----------------------------------------------------------------------


@pytest.mark.parametrize("judgement", ["confirmed", "dismissed"])
def test_a35_a_camera_finding_changes_no_result_spool_or_reservation(
    scene: Scene, judgement: str
) -> None:
    scene.load(1, "Black B", "08:06")
    hood = scene.start_print("Front hood and grille", 1, run="Plate 06")
    before = (scene.free("Black B"), hood.state, hood.version)
    assert before[0].reserved_g == 150

    found = alerts.report(
        scene.session, signal(AlertCategory.VISUAL_FAILURE, 1, attempt_id=hood.id)
    )
    inbox.answer(scene.session, OWNER, found.incident_id, value=judgement)
    scene.tell(hood)

    assert (scene.free("Black B"), hood.state, hood.version) == before


# --- The copy that the print keeps ----------------------------------------------------------------


def test_a_weighing_that_settles_an_open_line_completes_the_print(scene: Scene) -> None:
    label = scene.end(scene.start_print("Two-tone label", 1, 2))
    scene.confirm(label, {"Black A": "9", "White": None})
    assert label.usage_confirmed and not label.settlement_complete

    spools.record_reading(
        scene.session,
        OWNER,
        scene.spools["White"],
        NewReading(gross_g=Decimal(780), measured_at=at("19:00")),
    )
    printer.read_open_usage(scene.session)

    assert label.settlement_complete


def test_a_swap_during_a_confirmed_print_opens_it_again_and_its_undo_closes_it(
    scene: Scene,
) -> None:
    label = scene.end(scene.start_print("Test clip", 1))
    scene.confirm(label, {"Black A": "9"})
    assert label.settlement_complete

    changed = scene.load(1, "Black C", "18:10")
    assert changed.prints_with_open_lines == (label.id,)

    printer.read_open_usage(scene.session, changed.prints_with_open_lines)
    assert not label.settlement_complete

    [swap, *_], _ = activity.list_events(
        scene.session, ActivityFilter(actions=("slot.assigned",)), limit=1
    )
    spools.undo(scene.session, OWNER, swap.id)
    printer.read_open_usage(scene.session)
    assert label.settlement_complete


def test_a_printer_without_slots_prints_from_its_holder(session: Session) -> None:
    scene = empty_scene(session)
    scene.printer.capabilities = {}
    scene.add("Black A", 192)
    scene.add("Black B", 158)
    scene.load(None, "Black A")

    scene.start_print("Hook")

    assert scene.free("Black A").new_plates_g == 0
    assert scene.free("Black B").new_plates_g == 158


# --- What the screens about filament ask ----------------------------------------------------------


def test_only_a_fresh_status_knows_better_than_the_owner(scene: Scene) -> None:
    label = scene.start_print("Two-tone label", 1, 2)
    logged = attempts.log(
        scene.session, OWNER, NewAttempt(AttemptState.RUNNING, name="Hook", started_at=at("20:00"))
    )
    asked = [label.id, logged.id]

    scene.report_status(PrinterStatus.PRINTING)
    answers = printer.print_answers(scene.session, asked)
    assert [answers[one].status_is_fresh for one in asked] == [True, False]

    scene.report_status(PrinterStatus.PRINTING, seen=at("18:21"))
    assert not printer.print_answers(scene.session, asked)[label.id].status_is_fresh


def test_the_last_ended_print_is_one_of_the_same_kind(scene: Scene) -> None:
    first = scene.end(scene.start_print("First", 1), "18:40")
    scene.end(scene.start_print("Earlier", 1, started="12:00", seen="12:10"), "12:30")
    scene.start_print("Still running", 1, started="19:00", seen="19:10")

    assert printer.last_ended_print(scene.session, simulated=False) == first.id
    assert printer.last_ended_print(scene.session, simulated=True) is None


def test_the_reported_slots_say_how_old_they_are(scene: Scene) -> None:
    slots = printer.reported_slots(scene.session)
    assert (slots.slots, slots.active_channel) == ((), None)


def test_the_recording_gives_its_furthest_moment(session: Session) -> None:
    assert printer.demo_moment(session) is None

    empty_scene(session, is_demo=True)
    assert printer.demo_moment(session) == at("18:16")
