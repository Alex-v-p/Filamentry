""" "Save the 44 g with that print?" answered with Yes: one act and one undo (D4, H6; G8)."""

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEntry, ActivityFilter, UndoAvailability
from filamentry.core.errors import ConflictError
from filamentry.filament import service as filament
from filamentry.filament.schemas_weighing import WeighQuestion, WeighRequest
from filamentry.library import service as library
from filamentry.printer import service as printer
from filamentry.printer.contracts import AttemptState, WeighedPrint
from filamentry.printer.models import Attempt, AttemptContentRow
from filamentry.printer.result_contracts import NeedsNumber
from filamentry.printer.to_confirm import StillThere, why_it_needs_a_number
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from filamentry.spools.history_contracts import UndoOutcome
from tests.filament_scene import Scene, at, enclosure_scene, follow

pytestmark = pytest.mark.postgres


@pytest.fixture
def scene(session: Session) -> Scene:
    return enclosure_scene(session)


@pytest.fixture
def plate_06(scene: Scene) -> Attempt:
    """Failed, with 150 g reserved on Black B, which held 158 g."""
    scene.load(1, "Black B", "08:06")
    attempt = scene.start_print("Front hood and grille", 1, run="Plate 06")
    scene.end(attempt, state=AttemptState.FAILED)

    return attempt


def say_yes(scene: Scene, spool: str, gross_g: int, attempt: Attempt) -> WeighedPrint:
    return printer.confirm_from_weighing(
        scene.session,
        OWNER,
        scene.spools[spool],
        attempt.id,
        NewReading(gross_g=Decimal(gross_g), measured_at=at("19:00")),
        str(uuid4()),
    )


def amounts(scene: Scene, spool: str) -> tuple[object, ...]:
    """On the spool, reserved, free."""
    free = scene.free(spool)

    return free.net_g, free.reserved_g, free.free_g


def newest(session: Session, *actions: str) -> ActivityEntry:
    entries, _ = activity.list_events(session, ActivityFilter(actions=actions), limit=1)

    return entries[0]


def undo(session: Session, event_id: UUID) -> UndoOutcome:
    outcome = printer.undo_with_print(session, OWNER, event_id)
    assert outcome is not None

    return outcome


def test_yes_saves_only_the_weighing_and_use_and_ends_the_reservation(
    scene: Scene, plate_06: Attempt
) -> None:
    """D4, criterion 6."""
    saved = say_yes(scene, "Black B", 315, plate_06)

    assert saved.used_g == 44 and saved.is_complete
    assert amounts(scene, "Black B") == (114, 0, 114)
    assert plate_06.usage_confirmed
    [line] = plate_06.usage_lines
    assert (line["grams"], line["provenance"], line["channel"]) == ("44", "measured", 1)


def test_weighing_and_undo_preserve_the_report_without_confirming_parts(
    scene: Scene, plate_06: Attempt, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(library, "record_prints", lambda *_, **__: None)
    part = AttemptContentRow(attempt_id=plate_06.id, revision_id=uuid4(), copies=2)
    scene.session.add(part)
    scene.session.flush()

    say_yes(scene, "Black B", 315, plate_06)
    assert (part.good, part.failed, plate_06.owner_result) == (None, None, None)
    assert plate_06.usage_confirmed and plate_06.state == AttemptState.FAILED
    from filamentry.planner.follow.rows import is_confirmed

    [summary] = printer.attempts_for_runs(scene.session, [scene.runs["Plate 06"]])
    assert not is_confirmed(summary)
    reason = why_it_needs_a_number(scene.session, plate_06, [], StillThere(scene.session))
    assert reason == NeedsNumber.RESULT_NOT_KNOWN

    undo(scene.session, newest(scene.session, "spool.weighed").id)
    assert (part.good, part.failed) == (None, None)
    assert plate_06.owner_result is None and not plate_06.usage_confirmed


@pytest.mark.parametrize("entry", ["spool.weighed", "ledger.consumed"])
def test_undoing_either_entry_takes_back_both(scene: Scene, plate_06: Attempt, entry: str) -> None:
    say_yes(scene, "Black B", 315, plate_06)

    outcome = undo(scene.session, newest(scene.session, entry).id)

    [amount] = outcome.amounts
    assert amount.net_g_before == 114 and amount.net_g_after == 158
    assert amounts(scene, "Black B") == (158, 150, 8)
    assert (plate_06.usage_confirmed, plate_06.usage_lines) == (False, [])
    assert plate_06.state == AttemptState.FAILED

    for action in ("spool.weighed", "ledger.consumed"):
        assert newest(scene.session, action).undo.availability is UndoAvailability.UNDONE


def test_undoing_twice_is_refused_and_undoing_the_undo_puts_both_back(
    scene: Scene, plate_06: Attempt
) -> None:
    say_yes(scene, "Black B", 315, plate_06)
    weighed = newest(scene.session, "spool.weighed").id
    undone = undo(scene.session, weighed).event_id
    assert undone is not None

    with pytest.raises(ConflictError) as refused:
        printer.undo_with_print(scene.session, OWNER, weighed)

    assert refused.value.code == "already_undone"

    undo(scene.session, undone)

    with pytest.raises(ConflictError):
        printer.undo_with_print(scene.session, OWNER, undone)

    assert amounts(scene, "Black B") == (114, 0, 114)
    assert plate_06.settlement_complete

    # And once more.
    undo(scene.session, weighed)
    assert amounts(scene, "Black B") == (158, 150, 8)


def test_a_print_with_two_spools_waits_for_the_other_one(scene: Scene) -> None:
    label = scene.end(scene.start_print("Two-tone label", 1, 2))

    saved = say_yes(scene, "Black A", 383, label)

    assert saved.used_g == 9 and not saved.is_complete
    assert scene.free("Black A").new_plates_g == 9
    assert scene.free("White").new_plates_g == 0
    assert scene.free("White").is_upper_bound

    # The second one, on the same print, and back to only the first.
    second = say_yes(scene, "White", 780, label)
    assert second.used_g == 6 and second.is_complete
    assert [line["grams"] for line in label.usage_lines] == ["9", "6"]

    undo(scene.session, newest(scene.session, "ledger.consumed").id)
    assert sorted(str(line["grams"]) for line in label.usage_lines) == ["9", "None"]
    assert scene.free("Black A").net_g == 183


def test_confirmed_on_another_device_saves_the_weighing_alone(
    scene: Scene, plate_06: Attempt
) -> None:
    scene.confirm(plate_06, {"Black B": "44"})
    number = plate_06.settlement_number

    saved = say_yes(scene, "Black B", 315, plate_06)

    assert (saved.used_g, saved.name) == (None, "Front hood and grille")
    assert amounts(scene, "Black B")[0] == 114
    assert plate_06.settlement_number == number


@pytest.mark.parametrize(
    "why", ["still running", "unknown result", "not lighter", "another print too", "rough before"]
)
def test_a_weighing_that_does_not_tell_what_the_print_used_is_refused(
    scene: Scene, why: str
) -> None:
    scene.load(1, "Black B", "08:06")
    attempt = scene.start_print("Desk hook", 1, started="18:01")

    if why == "unknown result":
        scene.end(attempt, state=AttemptState.ENDED_UNKNOWN)
    elif why != "still running":
        scene.end(attempt)

    if why == "another print too":
        scene.end(scene.start_print("Clip", 1, started="18:41", seen="18:45"), "18:50")
    elif why == "rough before":
        spools.record_reading(
            scene.session,
            OWNER,
            scene.spools["Black B"],
            NewReading(rough_net_g=Decimal(150), measured_at=at("17:00")),
        )

    with pytest.raises(ConflictError) as refused:
        say_yes(scene, "Black B", 360 if why == "not lighter" else 315, attempt)

    assert refused.value.code == "print_not_measured"
    assert not attempt.usage_confirmed


def test_a_correction_of_the_grams_afterwards_ends_the_undo(
    scene: Scene, plate_06: Attempt
) -> None:
    say_yes(scene, "Black B", 315, plate_06)
    scene.confirm(plate_06, {"Black B": "46.5"}, corrects=plate_06.settlement_number)

    # The amount stays as weighed.
    assert amounts(scene, "Black B")[0] == 114

    with pytest.raises(ConflictError) as refused:
        printer.undo_with_print(scene.session, OWNER, newest(scene.session, "spool.weighed").id)

    assert refused.value.code == "cannot_be_undone"


def test_an_ordinary_weighing_is_not_undone_here(scene: Scene) -> None:
    spools.record_reading(
        scene.session, OWNER, scene.spools["Black B"], NewReading(gross_g=Decimal(356))
    )

    event_id = newest(scene.session, "spool.weighed").id
    assert printer.undo_with_print(scene.session, OWNER, event_id) is None


@pytest.mark.parametrize("answer", ["yes", "no", "from the form of the print"])
def test_only_a_weighing_saved_with_the_print_can_be_undone_after_a_newer_one(
    scene: Scene, plate_06: Attempt, monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    """Each weighing shows what the print used, but only "Yes" saved it with the print."""
    follow(monkeypatch)
    is_from_form = answer == "from the form of the print"
    request = WeighRequest(
        gross_g=Decimal(315),
        seen_question=None if is_from_form else WeighQuestion.MEASURED_PRINT,
        seen_attempt_id=None if is_from_form else plate_06.id,
        use_for_print=None if is_from_form else answer == "yes",
        for_attempt_id=plate_06.id if is_from_form else None,
    )
    saved = filament.save_weighing(
        scene.session, OWNER, scene.spools["Black B"], request, str(uuid4())
    )
    assert (saved.saved_with is not None) == (answer == "yes")

    newer = NewReading(gross_g=Decimal(310))
    result = spools.record_reading(scene.session, OWNER, scene.spools["Black B"], newer)
    assert result.is_latest

    availability = activity.get_event(scene.session, saved.event_id).undo.availability

    assert availability is (
        UndoAvailability.POSSIBLE if answer == "yes" else UndoAvailability.IMPOSSIBLE
    )
