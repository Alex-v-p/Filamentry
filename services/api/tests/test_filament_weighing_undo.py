"""Undoing a weighing that was saved with a print ("Yes"), and putting it back (D4, D9)."""

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.errors import ConflictError
from filamentry.filament import service as filament
from filamentry.filament.schemas_weighing import WeighQuestion, WeighRequest, WeighResult
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from tests.filament_scene import Scene, at, enclosure_scene, follow

pytestmark = pytest.mark.postgres


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)

    return enclosure_scene(session)


@pytest.fixture
def plate_06(scene: Scene) -> Attempt:
    """Failed on Black B, which has 150 g reserved for it."""
    scene.load(1, "Black B", "08:06")
    attempt = scene.start_print("Front hood and grille", 1, run="Plate 06")

    return scene.end(attempt, state=AttemptState.FAILED)


def print_on_grey(scene: Scene) -> Attempt:
    """Grey was weighed at 400 g before it, and nobody knew its empty weight."""
    grey = scene.add("Grey", None)
    before = NewReading(gross_g=Decimal(400), measured_at=at("09:00"))
    spools.record_reading(scene.session, OWNER, grey, before)
    scene.load(1, "Grey", "09:05")

    return scene.end(scene.start_print("Desk hook", 1))


def save(
    scene: Scene,
    spool: str,
    gross_g: int | None,
    *,
    yes_for: Attempt | None = None,
    **answers: object,
) -> WeighResult:
    """``yes_for``: the print that the weighing is saved with."""
    if yes_for is not None:
        answers |= {
            "seen_question": WeighQuestion.MEASURED_PRINT,
            "seen_attempt_id": yes_for.id,
            "use_for_print": True,
        }

    request = WeighRequest.model_validate({"gross_g": gross_g, **answers})

    return filament.save_weighing(scene.session, OWNER, scene.spools[spool], request, str(uuid4()))


def correct_tare(scene: Scene, spool: str, tare_g: int) -> UUID:
    """Returns the entry in the history."""
    spools.correct_tare(scene.session, OWNER, scene.spools[spool], Decimal(tare_g))
    corrections = ActivityFilter(actions=("spool.tare_corrected",))
    [entry], _ = activity.list_events(scene.session, corrections, limit=1)

    return entry.id


def net_and_tare(scene: Scene, spool: str) -> tuple[object, object]:
    """What is on the spool, and the empty weight that the next weighing goes by."""
    details = spools.get_spool(scene.session, scene.spools[spool])

    return details.stock.net_g, details.saved_tare_g


@pytest.mark.parametrize("entry", ["spool.weighed", "ledger.consumed"])
def test_undo_of_yes_stays_possible_after_a_newer_weighing(
    scene: Scene, plate_06: Attempt, entry: str
) -> None:
    save(scene, "Black B", 315, yes_for=plate_06)
    [first], _ = activity.list_events(scene.session, ActivityFilter(actions=(entry,)), limit=1)
    save(scene, "Black B", 310)

    undone = filament.undo(scene.session, OWNER, [first.id])

    # The newer weighing still counts, and the print waits to be confirmed again. The weighing
    # already has its loss, so its reservation makes the free grams no lower.
    assert scene.amounts("Black B") == [(109, 109)]
    assert scene.free("Black B").reserved_g == 0
    assert not plate_06.usage_confirmed
    assert plate_06.usage_lines == []
    # The ledger keeps the use and its reversal, which add up to nothing.
    ledger = spools.explain_balance(scene.session, scene.spools["Black B"])
    assert sum(step.grams or 0 for step in ledger.contained) == 0

    filament.undo(scene.session, OWNER, undone.event_ids[:1])

    assert scene.amounts("Black B") == [(109, 109)]
    assert scene.free("Black B").reserved_g == 0
    assert plate_06.usage_confirmed
    assert [line["grams"] for line in plate_06.usage_lines] == ["44"]


def test_undo_of_yes_waits_for_the_undo_of_its_correction(scene: Scene, plate_06: Attempt) -> None:
    saved = save(scene, "Black B", 315, yes_for=plate_06)
    save(scene, "Black B", None, stated_net_g=100, corrects_amount=True)

    with pytest.raises(ConflictError) as refused:
        filament.undo(scene.session, OWNER, [saved.event_id])

    assert refused.value.code == "cannot_be_undone"
    assert refused.value.context["reason"] == "corrected"


def test_an_empty_weight_saved_with_yes_stays_for_the_newer_weighing(
    scene: Scene, plate_06: Attempt
) -> None:
    saved = save(scene, "Black B", 315, tare_g=195, yes_for=plate_06)
    save(scene, "Black B", 310)

    filament.undo(scene.session, OWNER, [saved.event_id])

    details = spools.get_spool(scene.session, scene.spools["Black B"])
    assert (details.saved_tare_g, details.stock.net_g) == (Decimal(195), Decimal(115))


def test_yes_is_put_back_by_the_empty_weight_that_was_corrected_meanwhile(
    scene: Scene, plate_06: Attempt
) -> None:
    saved = save(scene, "Black B", 315, yes_for=plate_06)
    undone = filament.undo(scene.session, OWNER, [saved.event_id])
    correction = correct_tare(scene, "Black B", 205)

    filament.undo(scene.session, OWNER, undone.event_ids[:1])

    assert scene.amounts("Black B") == [(110, 110)]
    assert plate_06.usage_confirmed

    filament.undo(scene.session, OWNER, [correction])

    assert scene.amounts("Black B") == [(114, 114)]
    assert net_and_tare(scene, "Black B") == (114, 201)


def test_a_weighing_below_the_corrected_empty_weight_is_not_put_back(
    scene: Scene, plate_06: Attempt
) -> None:
    saved = save(scene, "Black B", 315, yes_for=plate_06)
    undone = filament.undo(scene.session, OWNER, [saved.event_id])
    # The weighing that is left was 359 g, so this is possible.
    correct_tare(scene, "Black B", 320)

    with pytest.raises(ConflictError) as refused, scene.session.begin_nested():
        filament.undo(scene.session, OWNER, undone.event_ids[:1])

    assert refused.value.code == "cannot_be_undone"
    assert refused.value.context["reason"] == "corrected"
    assert net_and_tare(scene, "Black B") == (39, 320)
    assert not plate_06.usage_confirmed


def test_undo_of_yes_leaves_a_later_empty_weight_on_the_weighing_that_waited(scene: Scene) -> None:
    hook = print_on_grey(scene)
    saved = save(scene, "Grey", 380, tare_g=195, yes_for=hook)
    save(scene, "Grey", 375)
    correction = correct_tare(scene, "Grey", 200)

    filament.undo(scene.session, OWNER, [saved.event_id])

    lines, _ = spools.spool_history(scene.session, scene.spools["Grey"], limit=24, offset=0)
    tares = {line.gross_g: line.tare_g for line in lines if line.gross_g is not None}
    assert tares[Decimal(400)] == 200
    assert net_and_tare(scene, "Grey") == (175, 200)

    # The weighing of 375 g went by the 195 g, so without the correction that counts again.
    filament.undo(scene.session, OWNER, [correction])

    assert net_and_tare(scene, "Grey") == (180, 195)


def test_undoing_yes_and_then_the_correction_keeps_one_empty_weight(
    scene: Scene, plate_06: Attempt
) -> None:
    saved = save(scene, "Black B", 315, tare_g=195, yes_for=plate_06)
    save(scene, "Black B", 310)
    correction = correct_tare(scene, "Black B", 200)

    filament.undo(scene.session, OWNER, [saved.event_id])
    assert net_and_tare(scene, "Black B") == (110, 200)

    filament.undo(scene.session, OWNER, [correction])
    assert net_and_tare(scene, "Black B") == (115, 195)


def test_an_empty_weight_that_only_the_undone_yes_had_does_not_come_back(scene: Scene) -> None:
    hook = print_on_grey(scene)
    saved = save(scene, "Grey", 380, tare_g=195, yes_for=hook)
    save(scene, "Grey", None, stated_net_g=170)
    correction = correct_tare(scene, "Grey", 200)

    filament.undo(scene.session, OWNER, [saved.event_id])
    filament.undo(scene.session, OWNER, [correction])

    assert net_and_tare(scene, "Grey") == (170, None)


def test_yes_put_back_after_a_newer_weighing_leaves_the_saved_empty_weight(
    scene: Scene, plate_06: Attempt
) -> None:
    saved = save(scene, "Black B", 315, tare_g=195, yes_for=plate_06)
    undone = filament.undo(scene.session, OWNER, [saved.event_id])
    # Goes by the 201 g from before again.
    save(scene, "Black B", 310, use_for_print=False)
    assert net_and_tare(scene, "Black B") == (109, 201)

    filament.undo(scene.session, OWNER, undone.event_ids[:1])

    assert plate_06.usage_confirmed
    assert net_and_tare(scene, "Black B") == (109, 201)

    # 1 g less on the scale is 1 g less on the spool.
    save(scene, "Black B", 309)
    assert net_and_tare(scene, "Black B") == (108, 201)


def test_yes_put_back_without_a_newer_weighing_brings_its_empty_weight_back(
    scene: Scene, plate_06: Attempt
) -> None:
    saved = save(scene, "Black B", 315, tare_g=195, yes_for=plate_06)
    undone = filament.undo(scene.session, OWNER, [saved.event_id])
    assert net_and_tare(scene, "Black B") == (158, 201)

    filament.undo(scene.session, OWNER, undone.event_ids[:1])

    assert net_and_tare(scene, "Black B") == (120, 195)


def test_undoing_the_newer_weighing_saves_the_empty_weight_of_the_one_before(
    scene: Scene, plate_06: Attempt
) -> None:
    saved = save(scene, "Black B", 315, tare_g=195, yes_for=plate_06)
    undone = filament.undo(scene.session, OWNER, [saved.event_id])
    newer = save(scene, "Black B", 310, use_for_print=False)
    filament.undo(scene.session, OWNER, undone.event_ids[:1])

    newer_undone = filament.undo(scene.session, OWNER, [newer.event_id])
    assert net_and_tare(scene, "Black B") == (120, 195)

    filament.undo(scene.session, OWNER, newer_undone.event_ids[:1])
    assert net_and_tare(scene, "Black B") == (109, 201)


def test_the_next_weighing_goes_by_the_empty_weight_of_the_last_one_left(
    scene: Scene, plate_06: Attempt
) -> None:
    saved = save(scene, "Black B", 315, tare_g=195, yes_for=plate_06)
    undone = filament.undo(scene.session, OWNER, [saved.event_id])
    newer = save(scene, "Black B", 310, use_for_print=False)
    filament.undo(scene.session, OWNER, undone.event_ids[:1])
    filament.undo(scene.session, OWNER, [newer.event_id])

    # 1 g less on the scale is 1 g less on the spool.
    save(scene, "Black B", 314)
    assert net_and_tare(scene, "Black B") == (119, 195)
