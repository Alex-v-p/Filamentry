"""The six unknown swap-time regressions and equivalent orders of owner answers."""

from dataclasses import replace
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.activity.models import ActivityRecord
from filamentry.core.errors import ConflictError
from filamentry.core.signals import Provenance
from filamentry.filament import service as filament
from filamentry.filament.schemas_slots import SlotChanged, SlotChangeRequest
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewRevision
from filamentry.printer import attempts, completion
from filamentry.printer import service as printer
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState, Capability, CapabilitySupport, OwnerResult
from filamentry.printer.models import Attempt
from filamentry.printer.saved_form import PrintTimes
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from filamentry.spools.contracts import SlotChange, SlotContent, SlotKind, UsageLine
from filamentry.spools.free_filament_types import HeldAs
from filamentry.spools.models import SettlementRow
from tests.filament_scene import Scene, at, follow
from tests.test_filament_slots_later import (
    booked,
    clip,
    confirm,
    correct,
    fill_slot,
    in_print,
    move_grams,
    new_scene,
    request,
    undo,
)
from tests.test_filament_slots_later_orders import PrintSteps, came_off

pytestmark = pytest.mark.postgres


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)
    return new_scene(session)


def weigh(scene: Scene, spool: str, net: int, when: str) -> None:
    spools.record_reading(
        scene.session,
        OWNER,
        scene.spools[spool],
        NewReading(gross_g=Decimal(net + 200), measured_at=at(when)),
    )


def check(
    scene: Scene,
    printed: Attempt,
    lines: dict[str, int | None],
    *,
    taken: tuple[int, int],
    available: tuple[int, int],
) -> None:
    """Check both copies of the saved lines, the net ledger entries and planner availability."""
    printer.read_open_usage(scene.session, [printed.id])
    assert booked(scene, printed) == lines
    names = ("Black A", "Black C")
    assert [came_off(scene, printed, spool) for spool in names] == [Decimal(g) for g in taken]
    assert [scene.free(spool).new_plates_g for spool in names] == [Decimal(g) for g in available]


@pytest.mark.parametrize("confirm_first", [False, True])
def test_withdrawn_swap_time_does_not_make_a_mid_print_weighing_earlier(
    scene: Scene, *, confirm_first: bool
) -> None:
    # Case 1. The scale may already have seen some of Black A's use.
    scene.load(1, "Black C")
    printed = scene.start_print("Clip", 1, started="10:00", seen="10:15")
    weigh(scene, "Black A", 188, "10:15")
    scene.load(1, "Black A", "10:30")
    scene.end(printed, "11:00")
    if confirm_first:
        confirm(scene, printed, ("Black A", "9"), ("Black C", "0"))
        assert scene.free("Black A").net_g == 179

    correct(scene, None)

    if confirm_first:
        assert scene.free("Black A").net_g == 188
        check(scene, printed, {"Black A": 9, "Black C": 0}, taken=(9, 0), available=(179, 176))
        [last], _ = spools.spool_ledger(scene.session, scene.spools["Black A"], limit=1, offset=0)
        assert last.balance_g == 188
    else:
        with (
            pytest.raises(ConflictError, match="weighed while this print"),
            scene.session.begin_nested(),
        ):
            confirm(scene, printed, ("Black A", "9"), ("Black C", "0"))

    completion.confirm(
        scene.session,
        OWNER,
        printed,
        completion.Confirmation(
            lines=(
                UsageLine(
                    scene.spools["Black A"],
                    1,
                    Decimal(9),
                    Provenance.MANUAL,
                    after_weigh_in_g=Decimal(5),
                ),
                UsageLine(scene.spools["Black C"], 1, Decimal(0), Provenance.MANUAL),
            ),
            corrects=printed.settlement_number if confirm_first else None,
        ),
        str(uuid4()),
    )
    assert scene.free("Black A").net_g == 183
    check(scene, printed, {"Black A": 9, "Black C": 0}, taken=(9, 0), available=(183, 176))


def test_a_planned_swap_has_no_linked_reservation_on_the_second_spool(scene: Scene) -> None:
    # Case 2. Plate 01 has a current 21.54 g estimate and a 27 g reservation on Black A.
    model = library.create_model(scene.session, OWNER, NewModel("Clip"))
    revision = library.add_revision(scene.session, OWNER, NewRevision(model.part_id, "a"))
    plate = imports.create_plate(
        scene.session,
        OWNER,
        NewPlate(
            model_id=model.model_id,
            name="Plate 01",
            contents=(PlateContent(revision, 1),),
            channels=(ChannelRequirement(1, "PETG", "Black", None, Decimal("21.54")),),
            duration_s=3600,
            provenance=Provenance.MANUAL,
        ),
    )
    scene.reserve("Black A", "Plate 01", "27", "21.54")
    scene.load(1, "Black A")
    printed = scene.start_print(
        "Plate 01", 1, started="10:00", seen="10:15", run="Plate 01", plate_id=plate
    )
    assert scene.free("Black A").reserved_g == 27
    [suggested] = spools.spools_of_print(scene.session, printed.id)
    assert suggested.estimate_g == Decimal("21.54")
    scene.load(1, "Black C", "10:30")
    scene.end(printed, "11:00")
    confirm(scene, printed, ("Black A", "9"), ("Black C", None))

    check(scene, printed, {"Black A": 9, "Black C": None}, taken=(9, 0), available=(183, 0))
    assert scene.free("Black C").reserved_g == 0
    assert all(hold.held_as is not HeldAs.LINKED_ESTIMATE for hold in scene.free("Black C").holds)

    confirm(scene, printed, ("Black A", "9"), ("Black C", "0"))
    check(scene, printed, {"Black A": 9, "Black C": 0}, taken=(9, 0), available=(183, 176))


def test_another_print_running_does_not_free_the_earlier_prints_spool(scene: Scene) -> None:
    # Case 3. Zero on the second print says nothing about the first one.
    scene.load(1, "Black A")
    first = clip(scene)
    confirm(scene, first, ("Black A", "9"))
    second = scene.start_print("Second clip", 1, started="12:00", seen="12:10")
    filament.change_slot(scene.session, OWNER, request(scene, None, spool="Black C"))
    assert scene.free("Black C").new_plates_g == 0

    scene.end(second, "13:00")
    confirm(scene, second, ("Black A", "4"), ("Black C", "0"))
    check(scene, first, {"Black A": 9, "Black C": None}, taken=(9, 0), available=(179, 0))
    assert came_off(scene, second, "Black A") == 4
    assert came_off(scene, second, "Black C") == 0
    confirm(scene, first, ("Black A", "9"), ("Black C", "0"))
    check(scene, first, {"Black A": 9, "Black C": 0}, taken=(9, 0), available=(179, 176))


def test_withdrawing_nine_oclock_opens_the_previous_spools_line(scene: Scene) -> None:
    # Case 4. Black C was there until Black A, previously known to be 09:00.
    fill_slot(scene)
    printed = clip(scene)
    confirm(scene, printed, ("Black A", "9"))
    change = correct(scene, None)
    check(scene, printed, {"Black A": 9, "Black C": None}, taken=(9, 0), available=(183, 0))

    put_back = undo(scene, change.event_id)
    check(scene, printed, {"Black A": 9}, taken=(9, 0), available=(183, 176))
    undo(scene, *put_back)
    check(scene, printed, {"Black A": 9, "Black C": None}, taken=(9, 0), available=(183, 0))

    weigh(scene, "Black C", 174, "11:30")
    check(scene, printed, {"Black A": 9, "Black C": None}, taken=(9, 0), available=(183, 174))
    assert printed.settlement_complete

    [reading], _ = activity.list_events(
        scene.session,
        ActivityFilter(item_ids=(scene.spools["Black C"],), actions=("spool.weighed",)),
        limit=1,
    )
    put_back_weight = undo(scene, reading.id)
    check(scene, printed, {"Black A": 9, "Black C": None}, taken=(9, 0), available=(183, 0))
    assert not printed.settlement_complete
    undo(scene, *put_back_weight)
    check(scene, printed, {"Black A": 9, "Black C": None}, taken=(9, 0), available=(183, 174))


def test_undo_merge_restores_grams_and_uses_the_now_unknown_start(scene: Scene) -> None:
    # Case 5. Black C was selected in place of the suggested Black A.
    fill_slot(scene)
    printed = clip(scene)
    confirm(scene, printed, ("Black C", "9"))
    owner = PrintSteps(scene, printed)
    owner.do("merge")
    owner.do("unknown")
    assert came_off(scene, printed, "Black C") == 0

    owner.do("undo merge")
    owner.settle_other()
    check(scene, printed, {"Black C": 9, "Black A": None}, taken=(0, 9), available=(0, 167))
    owner.do("09:30")
    owner.do("answer")
    check(scene, printed, {"Black A": 9, "Black C": 0}, taken=(9, 0), available=(183, 176))


def test_a_definite_time_closes_the_omitted_line_and_undo_restores_it(scene: Scene) -> None:
    # Case 6. The line came from submitting the form, while the swap time was unknown.
    fill_slot(scene)
    printed = clip(scene)
    correct(scene, None)
    confirm(scene, printed, ("Black A", "9"))
    check(scene, printed, {"Black A": 9, "Black C": None}, taken=(9, 0), available=(183, 0))

    change = correct(scene, "09:30")
    assert change.confirmed_prints == []
    check(scene, printed, {"Black A": 9}, taken=(9, 0), available=(183, 176))
    put_back = undo(scene, change.event_id)
    check(scene, printed, {"Black A": 9, "Black C": None}, taken=(9, 0), available=(183, 0))
    undo(scene, *put_back)
    check(scene, printed, {"Black A": 9}, taken=(9, 0), available=(183, 176))


@pytest.mark.parametrize(
    ("steps", "extra", "free_c"),
    [
        ("unknown, confirm", None, 0),
        ("confirm, unknown", None, 0),
        ("new unknown, confirm", None, 0),
        ("confirm, new unknown", None, 0),
        ("confirm, run second, unknown, finish second", None, 0),
        ("unknown, confirm, run second, finish second", None, 0),
        ("confirm, unknown, undo slot, put back slot", None, 0),
        ("unknown, confirm, merge, undo merge", None, 0),
        ("confirm, merge, unknown, undo merge", None, 0),
        ("before, unknown, confirm", None, 0),
        ("unknown, before, confirm", None, 0),
        ("during, unknown, confirm", None, 0),
        ("unknown, confirm, during", None, 0),
        ("after, unknown, confirm", None, 174),
        ("unknown, confirm, after", None, 174),
        ("confirm, unknown, after", None, 174),
        ("unknown, answer", 0, 176),
        ("answer, unknown", 0, 176),
    ],
)
def test_equivalent_owner_answers_have_the_same_ledger(
    scene: Scene, steps: str, extra: int | None, free_c: int
) -> None:
    if "new unknown" in steps:
        scene.load(1, "Black A", "09:00")
    else:
        fill_slot(scene)

    printed = clip(scene)
    owner = PrintSteps(scene, printed)
    second: Attempt | None = None
    weighing_at = {"before": "09:40", "during": "10:15", "after": "11:30"}

    for step in steps.split(", "):
        if step in weighing_at:
            weigh(scene, "Black C", 174, weighing_at[step])
        elif step == "new unknown":
            filament.change_slot(scene.session, OWNER, request(scene, None, spool="Black C"))
        elif step == "run second":
            second = scene.start_print("Second clip", 1, started="12:00", seen="12:10")
        elif step == "finish second":
            assert second is not None
            scene.end(second, "13:00")
            confirm(scene, second, ("Black A", "4"), ("Black C", "0"))
        else:
            owner.do(step)

    owner.settle_other()
    check(
        scene,
        printed,
        {"Black A": 9, "Black C": extra},
        taken=(9, 0),
        available=(183 if second is None else 179, free_c),
    )

    if second is not None:
        assert booked(scene, second) == {"Black A": 4, "Black C": 0}
        assert came_off(scene, second, "Black A") == 4
        assert came_off(scene, second, "Black C") == 0

    if free_c == 0:
        confirm(scene, printed, ("Black A", "9"), ("Black C", "0"))
        weighed = "before" in steps or "during" in steps
        check(
            scene,
            printed,
            {"Black A": 9, "Black C": 0},
            taken=(9, 0),
            available=(183 if second is None else 179, 174 if weighed else 176),
        )


@pytest.mark.parametrize(
    ("case", "steps"),
    [
        ("owner named", "confirm, unknown, definite"),
        ("owner named", "confirm, unknown, undo, redo, definite"),
        ("move", "confirm, unknown"),
        ("move", "unknown, confirm"),
        ("unknown print start", "unknown, confirm, definite"),
        ("unknown print start", "unknown, definite, confirm"),
        ("omitted", "unknown, confirm, definite"),
        ("omitted", "unknown, confirm, definite, undo, redo"),
    ],
)
@pytest.mark.parametrize(
    ("logged", "channel", "first", "second"),
    [
        pytest.param(False, 1, "Black A", "Black C", id="reported-feeder-a"),
        pytest.param(True, 1, "Black C", "Black A", id="logged-feeder-c"),
        pytest.param(False, None, "Black C", "Black A", id="reported-holder-c"),
        pytest.param(True, None, "Black A", "Black C", id="logged-holder-a"),
    ],
)
def test_original_and_provisional_lines_in_equivalent_orders(
    scene: Scene,
    case: str,
    steps: str,
    *,
    logged: bool,
    channel: int | None,
    first: str,
    second: str,
) -> None:
    if channel is None:
        scene.printer.capabilities = {
            **scene.printer.capabilities,
            Capability.CHANNELS: CapabilitySupport.UNSUPPORTED,
        }

    if case == "owner named":
        scene.load(channel, second, "08:05")
    elif case == "move":
        scene.load(1 if channel is None else None, second, "08:05")

    scene.load(channel, first, "09:00")
    print_start = None if case == "unknown print start" else at("10:00")

    def say(*lines: tuple[str, int | None]) -> completion.Confirmation:
        return completion.Confirmation(
            lines=tuple(
                UsageLine(
                    scene.spools[spool],
                    channel,
                    None if grams is None else Decimal(grams),
                    Provenance.MANUAL,
                )
                for spool, grams in lines
            ),
        )

    if logged:
        printed = attempts.log(
            scene.session,
            OWNER,
            NewAttempt(
                AttemptState.RUNNING,
                name="Clip",
                printer_id=scene.printer.id,
                started_at=print_start,
                form=say((first, None)),
            ),
        )
    else:
        printed = scene.start_print(
            "Clip",
            *((channel,) if channel is not None else ()),
            started="10:30" if print_start is None else "10:00",
            seen="10:30",
        )
        printed.started_at = print_start
        scene.end(printed, "11:00")

    saved_spool, grams = {
        "owner named": (first, None),
        "unknown print start": (second, 9),
    }.get(case, (first, 9))
    moved_spool = first if case == "owner named" else second
    definite = "10:00" if case == "unknown print start" else "12:00"

    def change(since: str | None) -> SlotChanged:
        return filament.change_slot(
            scene.session,
            OWNER,
            SlotChangeRequest(
                printer_id=scene.slots_id,
                channel=channel,
                slot_kind=SlotKind.EXTERNAL if channel is None else SlotKind.FEEDER,
                content=SlotContent.SPOOL,
                spool_id=scene.spools[moved_spool],
                since=None if since is None else at(since),
                since_unknown=since is None,
                move=case == "move",
            ),
        )

    undo_ids: tuple[UUID, ...] = ()
    changed = None

    for step in steps.split(", "):
        if step == "confirm":
            form = say((saved_spool, grams))

            if logged:
                if case == "unknown print start":
                    # The owner had already named the first spool when logging the running print.
                    form = say((saved_spool, grams), (first, None))

                form = replace(
                    form, result=OwnerResult.GOOD, times=PrintTimes(print_start, at("11:00"))
                )

            completion.confirm(scene.session, OWNER, printed, form, str(uuid4()))
        elif step in ("undo", "redo"):
            assert undo_ids
            undo_ids = tuple(undo(scene, *undo_ids))
        else:
            change_result = change(None if step == "unknown" else definite)
            assert change_result.event_id is not None
            undo_ids = (change_result.event_id,)

            if step == "definite":
                changed = change_result

    expected: dict[str, int | None] = {first: None, second: None}
    expected[saved_spool] = grams
    if case == "omitted":
        expected = {first: 9}
        assert changed is not None and changed.confirmed_prints == []
    elif case == "owner named":
        assert changed is not None
        [review] = changed.confirmed_prints
        assert review.attempt_id == printed.id
        assert review.from_spool.label == first and review.grams is None
    elif case == "unknown print start":
        assert set(in_print(scene, printed)) == {first, second}

    initial = {"Black A": 192, "Black C": 176}
    taken = dict.fromkeys(initial, 0)
    taken[saved_spool] = grams or 0
    free = {
        spool: 0 if spool in expected and expected[spool] is None else amount - taken[spool]
        for spool, amount in initial.items()
    }
    check(
        scene,
        printed,
        expected,
        taken=(taken["Black A"], taken["Black C"]),
        available=(free["Black A"], free["Black C"]),
    )
    completion.confirm(
        scene.session,
        OWNER,
        printed,
        replace(
            say(*((spool, amount or 0) for spool, amount in expected.items())),
            corrects=printed.settlement_number,
        ),
        str(uuid4()),
    )
    check(
        scene,
        printed,
        {spool: amount or 0 for spool, amount in expected.items()},
        taken=(taken["Black A"], taken["Black C"]),
        available=(192 - taken["Black A"], 176 - taken["Black C"]),
    )


def old_opening(scene: Scene, printed: Attempt, event_id: UUID) -> None:
    """0c8fa100 recorded the opening in Activity only. Reload those rows as on upgrade."""
    session = scene.session
    opening = session.get_one(ActivityRecord, event_id)
    opening.facts = {
        **opening.facts,
        "opened_lines": [
            {"attempt_id": str(printed.id), "spool_id": str(scene.spools["Black C"]), "channel": 1}
        ],
    }
    settlement = session.scalars(
        select(SettlementRow).where(
            SettlementRow.attempt_id == printed.id, SettlementRow.number == 2
        )
    ).one()
    assert settlement.forms_shown == []
    settlement.opened_lines = []
    session.flush()
    session.expire_all()


@pytest.mark.parametrize(
    ("steps", "expected"),
    [
        ("no slot, confirm, unknown", {"Black A": 9, "Black C": None}),
        ("no slot, unknown, confirm", {"Black A": 9, "Black C": None}),
        ("no slot, unknown, confirm, definite", {"Black A": 9}),
        ("no slot, confirm, unknown, definite", {"Black A": 9}),
        ("unknown, confirm, name, definite", {"Black A": 9, "Black C": None}),
        ("confirm, unknown, name, definite", {"Black A": 9, "Black C": None}),
        ("unknown, confirm, correct and name, definite", {"Black A": 8, "Black C": None}),
        ("unknown, confirm, confirm, definite", {"Black A": 9}),
        ("unknown, confirm, correct, definite", {"Black A": 8}),
        ("confirm, unknown, upgrade, definite", {"Black A": 9}),
        ("confirm, unknown, upgrade, confirm, definite", {"Black A": 9}),
        ("confirm, unknown, upgrade, definite, undo, redo", {"Black A": 9}),
        ("confirm, unknown, upgrade, name, definite", {"Black A": 9, "Black C": None}),
    ],
)
def test_slot_evidence_and_saved_answers_in_order(
    scene: Scene, steps: str, expected: dict[str, int | None]
) -> None:
    scene.load(1, "Black A", "09:00")
    printed = (
        scene.end(scene.start_print("Clip", started="10:00", seen="10:30"), "11:00")
        if "no slot" in steps
        else clip(scene)
    )
    events: tuple[UUID, ...] = ()
    for step in steps.split(", "):
        if step == "no slot":
            assert in_print(scene, printed) == [None]
        elif step in ("unknown", "definite"):
            since = None if step == "unknown" else "12:00"
            change = filament.change_slot(
                scene.session, OWNER, request(scene, since, spool="Black C")
            )
            assert change.event_id is not None
            events = (change.event_id,)
        elif step == "upgrade":
            old_opening(scene, printed, events[0])
        elif step in ("undo", "redo"):
            events = tuple(undo(scene, *events))
        elif step == "confirm" and "no slot" in steps:
            scene.confirm(printed, {"Black A": "9"})
        elif step in ("confirm", "correct"):
            confirm(scene, printed, ("Black A", "9" if step == "confirm" else "8"))
        else:
            assert step in ("name", "correct and name")
            confirm(scene, printed, ("Black A", "9" if step == "name" else "8"), ("Black C", None))

    grams = expected["Black A"]
    assert grams is not None
    held = "Black C" in expected
    check(scene, printed, expected, taken=(grams, 0), available=(192 - grams, 0 if held else 176))
    assert printed.settlement_complete is (not held)
    if held:
        weigh(scene, "Black C", 174, "11:30")
        check(scene, printed, expected, taken=(grams, 0), available=(192 - grams, 174))
        assert printed.settlement_complete


@pytest.mark.parametrize(
    "steps",
    [
        "weigh, 10:30, confirm, 10:05",
        "weigh, 10:30, confirm, 10:05, undo, redo",
        "weigh, 10:30, confirm, 10:40, 10:05",
        "weigh, 10:30, 10:40, confirm, 10:05",
        "weigh, 10:30, confirm, 10:40",
    ],
)
def test_known_day_keeps_the_0c8fa100_balance_and_history(scene: Scene, steps: str) -> None:
    """The weighing at 10:15 preceded Black C's booked use. Later edits don't rebook it."""
    scene.load(1, "Black A", "09:00")
    printed = clip(scene)
    events: tuple[UUID, ...] = ()
    for step in steps.split(", "):
        if step == "weigh":
            weigh(scene, "Black C", 176, "10:15")
        elif step == "confirm":
            confirm(scene, printed, ("Black A", "0"), ("Black C", "9"))
        elif step in ("undo", "redo"):
            events = tuple(undo(scene, *events))
        else:
            change = filament.change_slot(
                scene.session, OWNER, request(scene, step, spool="Black C")
            )
            assert change.event_id is not None
            events = (change.event_id,)

        if printed.usage_confirmed:
            check(scene, printed, {"Black A": 0, "Black C": 9}, taken=(0, 9), available=(192, 167))
            assert scene.free("Black C").net_g == 167
            assert not scene.free("Black C").is_upper_bound
            spool_id = scene.spools["Black C"]
            [last], _ = spools.spool_ledger(scene.session, spool_id, limit=1, offset=0)
            history, _ = spools.spool_history(scene.session, spool_id, limit=100, offset=0)
            [entry] = [row for row in history if row.attempt_id == printed.id]
            assert (last.balance_g, entry.left_g, entry.left_is_at_most) == (
                Decimal(167),
                Decimal(167),
                False,
            )


def test_withdrawing_a_swap_after_empty_and_undo_both_keep_the_hold(scene: Scene) -> None:
    scene.load(1, "Black A")
    printed = clip(scene)
    confirm(scene, printed, ("Black A", "9"))
    scene.load(1, None, "10:10")
    scene.load(1, "Black C", "10:30")
    assert scene.free("Black C").new_plates_g == 0
    changed = filament.change_slot(scene.session, OWNER, request(scene, None, spool="Black C"))
    assert scene.free("Black C").new_plates_g == 0
    undo(scene, changed.event_id)
    assert scene.free("Black C").new_plates_g == 0
    confirm(scene, printed, ("Black A", "9"), ("Black C", "0"))
    check(scene, printed, {"Black A": 9, "Black C": 0}, taken=(9, 0), available=(183, 176))


@pytest.mark.parametrize("part", [None, 5])
def test_giving_the_actual_start_resolves_only_an_unknown_weighing_split(
    scene: Scene, part: int | None
) -> None:
    scene.load(1, "Black A")
    printed = scene.start_print("Clip", 1, started="10:00", seen="10:15")
    weigh(scene, "Black C", 176, "10:15")
    spools.assign_slot(
        scene.session,
        OWNER,
        SlotChange(
            scene.slots_id,
            SlotKind.FEEDER,
            1,
            scene.spools["Black C"],
            since_unknown=True,
            now=at("10:30"),
        ),
    )
    scene.end(printed, "11:00")
    form = completion.Confirmation(
        lines=(
            UsageLine(scene.spools["Black A"], 1, Decimal(0), Provenance.MANUAL),
            UsageLine(
                scene.spools["Black C"],
                1,
                Decimal(9),
                Provenance.MANUAL,
                part_after_unknown=part is None,
                after_weigh_in_g=None if part is None else Decimal(part),
            ),
        )
    )
    completion.confirm(scene.session, OWNER, printed, form, str(uuid4()))
    before = 176 if part is None else 171
    assert scene.free("Black C").net_g == before
    changed = filament.change_slot(scene.session, OWNER, request(scene, "10:30", spool="Black C"))
    expected = 167 if part is None else 171
    assert scene.free("Black C").net_g == expected
    assert not scene.free("Black C").is_upper_bound
    [last], _ = spools.spool_ledger(scene.session, scene.spools["Black C"], limit=1, offset=0)
    assert last.balance_g == expected
    undo(scene, changed.event_id)
    assert scene.free("Black C").net_g == before


def test_a_surviving_move_uses_the_number_after_closing_a_suggestion(scene: Scene) -> None:
    scene.add("Black B", 150)
    scene.load(1, "Black A")
    printed = clip(scene)
    confirm(scene, printed, ("Black B", "9"))
    filament.change_slot(scene.session, OWNER, request(scene, None, spool="Black C"))
    changed = filament.change_slot(scene.session, OWNER, request(scene, "09:00", spool="Black C"))
    [asked] = changed.confirmed_prints
    assert asked.from_spool.id == scene.spools["Black B"]
    assert (
        asked.settlement_number == spools.attempt_usage(scene.session, printed.id).settlement_number
    )
    assert move_grams(scene, changed)
    assert came_off(scene, printed, "Black B") == 0
    assert came_off(scene, printed, "Black C") == 9


def test_editing_only_the_end_preserves_the_origin_of_open_lines(scene: Scene) -> None:
    scene.load(1, "Black A")
    printed = attempts.log(
        scene.session,
        OWNER,
        NewAttempt(
            AttemptState.SUCCEEDED,
            name="Clip",
            printer_id=scene.printer.id,
            started_at=at("10:00"),
            ended_at=at("11:00"),
            form=completion.Confirmation(
                lines=(UsageLine(scene.spools["Black A"], None, Decimal(9), Provenance.MANUAL),)
            ),
        ),
    )
    filament.change_slot(scene.session, OWNER, request(scene, None, spool="Black C"))
    printer.read_open_usage(scene.session, [printed.id])
    assert booked(scene, printed) == {"Black A": 9, "Black C": None}
    completion.confirm(
        scene.session,
        OWNER,
        printed,
        completion.Confirmation(times=PrintTimes(at("10:00"), at("11:05"))),
        str(uuid4()),
    )
    check(scene, printed, {"Black A": 9, "Black C": None}, taken=(9, 0), available=(183, 0))
    filament.change_slot(scene.session, OWNER, request(scene, "12:00", spool="Black C"))
    check(scene, printed, {"Black A": 9}, taken=(9, 0), available=(183, 176))


@pytest.mark.parametrize("confirm_first", [False, True])
def test_the_owner_can_settle_a_definite_swap_without_a_reported_slot(
    scene: Scene, *, confirm_first: bool
) -> None:
    scene.load(1, "Black A")
    printed = scene.end(scene.start_print("Clip", started="10:00", seen="10:30"), "11:00")
    if confirm_first:
        scene.confirm(printed, {"Black A": "9"})
    scene.load(1, "Black C", "10:30")
    if not confirm_first:
        scene.confirm(printed, {"Black A": "9"})
    printer.read_open_usage(scene.session, [printed.id])
    assert scene.free("Black C").new_plates_g == 0
    assert "Black C" in in_print(scene, printed)
    scene.confirm(printed, {"Black A": "9", "Black C": "0"}, corrects=printed.settlement_number)
    check(scene, printed, {"Black A": 9, "Black C": 0}, taken=(9, 0), available=(183, 176))


def test_naming_the_other_filament_releases_the_remaining_candidates(scene: Scene) -> None:
    scene.add("Black B", 150)
    scene.load(1, "Black A")
    scene.load(2, "Black B")
    printed = scene.end(scene.start_print("Clip", started="10:00", seen="10:30"), "11:00")
    first = UsageLine(scene.spools["Black A"], None, Decimal(9), Provenance.MANUAL)
    other = UsageLine(None, None, Decimal(5), Provenance.MANUAL)
    completion.confirm(
        scene.session, OWNER, printed, completion.Confirmation(lines=(first, other)), str(uuid4())
    )
    assert scene.free("Black B").new_plates_g == 0
    filament.change_slot(scene.session, OWNER, request(scene, None, spool="Black C"))
    assert scene.free("Black B").new_plates_g == 0
    assert scene.free("Black C").new_plates_g == 0
    completion.confirm(
        scene.session,
        OWNER,
        printed,
        completion.Confirmation(
            lines=(
                first,
                replace(other, spool_id=scene.spools["Black B"]),
                UsageLine(scene.spools["Black C"], 1, Decimal(0), Provenance.MANUAL),
            ),
            corrects=printed.settlement_number,
        ),
        str(uuid4()),
    )
    assert scene.free("Black B").new_plates_g == 145
    assert came_off(scene, printed, "Black B") == 5
    check(
        scene,
        printed,
        {"Black A": 9, "Black B": 5, "Black C": 0},
        taken=(9, 0),
        available=(183, 176),
    )
