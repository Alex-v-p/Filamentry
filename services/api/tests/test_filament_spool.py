"""One spool, its history, used up, labels, a new one and undo (G10, G24; C14, C15, T16, T17)."""

from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.errors import ConflictError
from filamentry.filament import service as filament
from filamentry.filament.schemas_actions import UndoResult
from filamentry.filament.schemas_spool import SpoolPage
from filamentry.filament.schemas_weighing import WeighQuestion, WeighRequest
from filamentry.printer.contracts import AttemptState
from filamentry.spools import service as spools
from filamentry.spools.administration import (
    EntryKind,
    NewAdjustment,
    UsedUpObstacle,
)
from filamentry.spools.free_filament_types import HoldPhase
from filamentry.spools.history_contracts import HistoryKind
from tests.filament_scene import Scene, at, enclosure_scene, follow

pytestmark = pytest.mark.postgres


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)

    return enclosure_scene(session)


def page(scene: Scene, spool: str) -> SpoolPage:
    return filament.spool_page(scene.session, scene.spools[spool])


def undo_newest(scene: Scene, action: str) -> UndoResult:
    [entry], _ = activity.list_events(scene.session, ActivityFilter(actions=(action,)), limit=1)

    return filament.undo(scene.session, OWNER, [entry.id])


# --- The page of a spool --------------------------------------------------------------------------


def test_the_plates_and_prints_on_a_spool_stand_as_rows(scene: Scene) -> None:
    """D4, criterion 51: plate 01, planned on Black A, prints from Black C."""
    scene.load(3, "Black C", "08:06")
    scene.start_print("Plate 01", 3, run="Plate 01")

    black_a = {hold.label: hold for hold in page(scene, "Black A").holds}
    assert black_a["Plate 01"].phase is HoldPhase.ON_ANOTHER_SPOOL
    assert [one.label for one in black_a["Plate 01"].other_spools] == ["Black C"]
    assert black_a["Rear sleeve"].phase is HoldPhase.PLANNED

    found = page(scene, "Black C")
    assert [one.name for one in found.prints_in_the_way] == ["Plate 01"]
    assert found.slot is not None and found.slot.channel == 3


def test_the_slots_of_a_spool_stand_newest_first(scene: Scene) -> None:
    scene.load(3, "Black A", "12:00", move=True)
    scene.load(None, "Black A", "13:00", move=True)

    assert [(one.channel, one.loaded_until) for one in page(scene, "Black A").slots] == [
        (None, None),
        (3, at("13:00")),
        (1, at("12:00")),
    ]


def test_c15_t17_what_the_last_print_cost(scene: Scene) -> None:
    scene.add("Black E", 500, price="21.99")
    scene.load(3, "Black E", "08:06")
    assert page(scene, "Black E").last_print is None

    sleeve = scene.end(scene.start_print("Rear sleeve", 3))
    scene.confirm(sleeve, {"Black E": "12.7"})
    cost = page(scene, "Black E").last_print
    assert cost is not None
    assert (cost.grams, cost.cost, cost.is_minimum) == (Decimal("12.7"), Decimal("0.28"), False)
    assert cost.cost_exact == Decimal("0.279273")

    # T17.2: corrected, and T17.3: without a price it is unknown.
    scene.confirm(sleeve, {"Black E": "50"}, corrects=sleeve.settlement_number)
    cost = page(scene, "Black E").last_print
    assert cost is not None and cost.cost == Decimal("1.10")
    dumped = cost.model_dump(mode="json")
    assert (dumped["cost"], dumped["cost_exact"]) == ("1.10", "1.0995")

    scene.confirm(scene.end(scene.start_print("Hook", 1)), {"Black A": "5"})
    cost = page(scene, "Black A").last_print
    assert cost is not None and cost.cost is None


def test_t17_4_with_one_price_missing_the_cost_is_the_known_part(scene: Scene) -> None:
    scene.add("Black E", 500, price="20.00")
    scene.load(3, "Black E", "08:06")
    label = scene.end(scene.start_print("Two-tone label", 2, 3))
    scene.confirm(label, {"Black E": "44", "White": "6"})

    cost = spools.attempt_costs(scene.session, [label.id])[label.id]
    assert (cost.known_cost, cost.complete) == (Decimal("0.88"), False)


def test_t7_a_repeated_form_stands_once_in_the_history(scene: Scene) -> None:
    clip = scene.end(scene.start_print("Test clip", 1))
    scene.confirm(clip, {"Black A": "9"})
    scene.confirm(clip, {"Black A": "9"})
    found = filament.spool_history(scene.session, scene.spools["Black A"], limit=24, offset=0)

    assert [line.kind for line in found.items] == [
        HistoryKind.ALREADY_RECORDED,
        HistoryKind.PRINT,
        HistoryKind.FIRST_AMOUNT,
    ]
    assert [line.left_g for line in found.items] == [183, 183, 192]


# --- Used up --------------------------------------------------------------------------------------


def test_c14_what_stands_in_the_way_of_used_up_is_told_and_refused(scene: Scene) -> None:
    obstacle = page(scene, "Black A").cannot_be_used_up
    assert obstacle is not None and obstacle.obstacle is UsedUpObstacle.OPEN_RESERVATIONS

    scene.add("Black E", 20)
    both = [scene.spools["Black E"], scene.spools["Black A"]]

    with pytest.raises(ConflictError) as refused, scene.session.begin_nested():
        filament.mark_used_up(scene.session, OWNER, both)

    assert refused.value.code == "open_reservations"
    assert page(scene, "Black E").retired_at is None


def test_used_up_leaves_its_slot_and_undo_puts_it_back(scene: Scene) -> None:
    scene.add("Black E", 20)
    scene.load(3, "Black E", "08:06")
    marked = filament.mark_used_up(scene.session, OWNER, [scene.spools["Black E"]])

    [gone] = marked.spools
    assert (gone.net_g, gone.left and gone.left.channel) == (Decimal(20), 3)
    assert page(scene, "Black E").slot is None

    assert marked.event_id is not None
    [back] = filament.undo(scene.session, OWNER, [marked.event_id]).back_in_slot
    assert (back.spool.label, back.is_back) == ("Black E", True)

    # The same twice changes nothing.
    filament.mark_used_up(scene.session, OWNER, [scene.spools["Black E"]])
    again = filament.mark_used_up(scene.session, OWNER, [scene.spools["Black E"]])
    assert again.event_id is None


def test_undoing_use_again_names_the_slot_that_it_leaves(scene: Scene) -> None:
    spool_id = scene.add("Black E", 20)
    filament.mark_used_up(scene.session, OWNER, [spool_id])
    assert filament.use_again(scene.session, OWNER, spool_id, None).net_g == 20
    scene.load(3, "Black E", "08:06")

    [left] = undo_newest(scene, "spool.restored").back_in_slot
    assert (left.is_back, left.left and left.left.channel) == (False, 3)


def test_use_again_with_a_taken_name_needs_another(scene: Scene) -> None:
    first = scene.add("Black E", 20)
    filament.mark_used_up(scene.session, OWNER, [first])
    scene.add("Black E", 900)

    with pytest.raises(ConflictError) as refused, scene.session.begin_nested():
        filament.use_again(scene.session, OWNER, first, None)

    assert refused.value.code == "label_in_use"
    assert filament.use_again(scene.session, OWNER, first, "Black F").spool.label == "Black F"


# --- Undo -----------------------------------------------------------------------------------------


def test_c32_an_undo_counts_from_the_moment_of_what_it_takes_back(scene: Scene) -> None:
    spools.adjust_spool(
        scene.session,
        OWNER,
        scene.spools["Black A"],
        NewAdjustment(EntryKind.DISPOSAL, Decimal(10), occurred_at=at("09:00")),
    )
    weighed = WeighRequest(gross_g=Decimal(387))
    filament.save_weighing(scene.session, OWNER, scene.spools["Black A"], weighed, "weigh")

    [amount] = undo_newest(scene, "ledger.adjusted").amounts
    # "No change", because it was weighed since.
    assert (amount.net_g_before, amount.net_g_after) == (Decimal(187), Decimal(187))


def test_a_preview_of_an_undo_changes_nothing(scene: Scene) -> None:
    request = WeighRequest(gross_g=Decimal(356))
    saved = filament.save_weighing(scene.session, OWNER, scene.spools["Black B"], request, "weigh")

    preview = filament.preview_undo(scene.session, [saved.event_id])
    [amount] = preview.amounts
    assert (preview.event_ids, amount.net_g_before, amount.net_g_after) == (
        [],
        Decimal(155),
        Decimal(158),
    )
    assert scene.free("Black B").net_g == 155

    done = filament.undo(scene.session, OWNER, [saved.event_id])
    assert done.amounts == preview.amounts and len(done.event_ids) == 1
    assert scene.free("Black B").net_g == 158


def test_undoing_a_weighing_saved_with_a_print_gives_the_print_back(scene: Scene) -> None:
    scene.load(1, "Black B", "08:06")
    hood = scene.start_print("Front hood and grille", 1, run="Plate 06")
    scene.end(hood, state=AttemptState.FAILED)
    request = WeighRequest(
        gross_g=Decimal(315),
        seen_question=WeighQuestion.MEASURED_PRINT,
        seen_attempt_id=hood.id,
        use_for_print=True,
    )
    saved = filament.save_weighing(scene.session, OWNER, scene.spools["Black B"], request, "weigh")

    preview = filament.preview_undo(scene.session, [saved.event_id])
    assert hood.usage_confirmed

    done = filament.undo(scene.session, OWNER, [saved.event_id])
    assert done.amounts == preview.amounts
    assert not hood.usage_confirmed
    assert (scene.free("Black B").net_g, scene.free("Black B").free_g) == (
        Decimal(158),
        Decimal(8),
    )


# --- A new spool ----------------------------------------------------------------------------------


def test_a_new_spool_starts_with_a_free_name_and_the_empty_weight_of_a_similar_one(
    scene: Scene,
) -> None:
    start = filament.new_spool_start(scene.session, colour="Black", material="petg", brand=None)
    assert (start.name, start.expected_code) == ("Black D", "B-04")
    assert start.empty_weight is not None
    assert (start.empty_weight.tare_g, start.empty_weight.label) == (Decimal(202), "White")

    for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
        scene.add(f"Black {letter}", None)

    start = filament.new_spool_start(scene.session, colour="Black", material="PLA", brand=None)
    assert (start.name, start.empty_weight) == ("Black AA", None)


def test_a_new_spool_without_a_colour_has_no_name_and_the_letter_u(scene: Scene) -> None:
    start = filament.new_spool_start(scene.session, colour=None, material=None, brand=None)

    assert (start.name, start.expected_code) == (None, "U-01")
