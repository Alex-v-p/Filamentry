"""Slots: what is there, a change and what it does to prints (G14, G19, G22; T5, C12, C25, C28)."""

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.settings import get_settings
from filamentry.filament import service as filament
from filamentry.filament.schemas_slots import (
    ColourAnswerRequest,
    FilamentSlots,
    LateSwapMove,
    LateSwapRequest,
    PrintChange,
    SlotChanged,
    SlotChangeRequest,
    SlotOut,
)
from filamentry.printer.contracts import SourceKind
from filamentry.spools.contracts import SlotContent, SlotKind, SlotStart
from filamentry.spools.models import SlotInterval
from tests.filament_scene import Scene, at, enclosure_scene, follow

pytestmark = pytest.mark.postgres


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)

    return enclosure_scene(session)


def request(
    scene: Scene,
    channel: int | None,
    spool: str | None = None,
    *,
    since: str | None = None,
    content: SlotContent | None = None,
    move: bool = False,
    since_unknown: bool = False,
    printer_id: UUID | None = None,
) -> SlotChangeRequest:
    return SlotChangeRequest(
        printer_id=printer_id or scene.slots_id,
        slot_kind=SlotKind.EXTERNAL if channel is None else SlotKind.FEEDER,
        channel=channel,
        content=content or (SlotContent.EMPTY if spool is None else SlotContent.SPOOL),
        spool_id=None if spool is None else scene.spools[spool],
        since=None if since is None else at(since),
        since_unknown=since_unknown,
        move=move,
    )


def change(scene: Scene, *args: object, **options: object) -> SlotChanged:
    return filament.change_slot(
        scene.session,
        OWNER,
        request(scene, *args, **options),  # type: ignore[arg-type]
    )


def slot(found: FilamentSlots, channel: int) -> SlotOut:
    return next(one for one in found.slots if one.channel == channel)


def show(scene: Scene) -> FilamentSlots:
    return filament.filament_slots(scene.session)


# --- What is there --------------------------------------------------------------------------------


def test_t5_empty_and_unknown_are_different(scene: Scene) -> None:
    scene.report_slots(*({"channel": number} for number in (1, 2, 3, 4)))
    found = show(scene)

    assert [one.content for one in found.slots] == [
        SlotContent.SPOOL,
        SlotContent.SPOOL,
        SlotContent.EMPTY,
        SlotContent.UNKNOWN,
    ]
    assert found.holder.content is SlotContent.UNKNOWN
    first = slot(found, 1)
    assert first.spool is not None and first.amount is not None
    assert (first.spool.label, first.amount.free_g, first.since) == (
        "Black A",
        Decimal(18),
        at("08:05"),
    )


def test_the_slot_in_use_says_whether_that_is_now(scene: Scene) -> None:
    active = {"channel": 2, "active": True}
    scene.report_slots({"channel": 1}, active)
    found = show(scene)
    assert (found.active_channel, found.active_is_fresh, slot(found, 2).in_use) == (2, True, True)

    scene.report_slots({"channel": 1}, active, seen=at("18:16"))
    found = show(scene)
    assert (found.active_is_fresh, found.active_seen_at) == (False, at("18:16"))


def test_without_a_printer_the_own_slots_are_there_and_can_be_changed(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FILAMENTRY_CC2_ENABLED")
    get_settings.cache_clear()
    found = show(scene)
    assert (found.source, [one.channel for one in found.slots]) == (SourceKind.OFF, [1, 2, 3, 4])
    assert slot(found, 4).content is SlotContent.UNKNOWN

    change(scene, None, "Black B", printer_id=found.printer_id)
    holder = show(scene).holder
    assert holder.spool is not None and holder.spool.label == "Black B"


# --- Another colour reported ----------------------------------------------------------------------


def test_c25_colours_are_compared_by_name_and_the_answer_stands(scene: Scene) -> None:
    def report(colour: str) -> str | None:
        scene.report_slots({"channel": 1}, {"channel": 2, "colour_name": colour})

        return slot(show(scene), 2).colour_note

    assert report("#FFFFFF") is None
    assert report("#000000") == "Black"
    assert report("black") == "Black"

    answer = ColourAnswerRequest(
        printer_id=scene.slots_id,
        slot_kind=SlotKind.FEEDER,
        channel=2,
        spool_id=scene.spools["White"],
        reported_colour="Black",
    )
    assert filament.keep_spool_in_slot(scene.session, OWNER, answer)
    assert not filament.keep_spool_in_slot(scene.session, OWNER, answer)
    assert slot(show(scene), 2).colour_note is None
    # Another code of the same name is the same report, another name isn't.
    assert report("#010101") is None
    assert report("#C2362C") == "Red"

    with pytest.raises(ConflictError) as refused:
        filament.keep_spool_in_slot(scene.session, OWNER, answer)

    assert refused.value.code == "reported_colour_changed"


def test_an_unknown_colour_or_an_empty_slot_gives_no_note(scene: Scene) -> None:
    scene.report_slots({"channel": 1}, {"channel": 3, "colour_name": "#FFFFFF"})

    assert [one.colour_note for one in show(scene).slots] == [None] * 4


# --- Changing a slot ------------------------------------------------------------------------------


def test_c11_a_spool_is_in_one_slot_at_most(scene: Scene) -> None:
    scene.report_slots({"channel": 1}, {"channel": 2}, {"channel": 3})
    preview = filament.preview_slot_change(scene.session, request(scene, 3, "Black A"))
    assert preview.leaves is not None and preview.leaves.channel == 1

    with pytest.raises(ConflictError) as refused, scene.session.begin_nested():
        change(scene, 3, "Black A")

    assert refused.value.code == "spool_in_other_slot"

    moved = change(scene, 3, "Black A", move=True)
    assert moved.left is not None and moved.left.channel == 1
    found = show(scene)
    assert slot(found, 3).spool is not None
    assert (slot(found, 1).content, slot(found, 1).since) == (SlotContent.EMPTY, moved.since)


def test_c28_loading_the_holder_empties_the_slot(scene: Scene) -> None:
    change(scene, None, "Black A", move=True)

    found = show(scene)
    assert found.holder.spool is not None and found.holder.spool.label == "Black A"
    assert all(one.spool is None or one.spool.label != "Black A" for one in found.slots)


def test_c12_a_change_before_the_print_started_moves_it(scene: Scene) -> None:
    """18:00, entered while the label that started at 18:01 prints."""
    label = scene.start_print("Two-tone label", 1, 2)
    wanted = request(scene, 1, "Black C", since="18:00")
    preview = filament.preview_slot_change(scene.session, wanted)

    [print_] = preview.prints
    assert (print_.attempt_id, print_.change, print_.is_running) == (
        label.id,
        PrintChange.MOVES,
        True,
    )
    assert {one.label for one in print_.after} == {"Black C", "White"}
    # A preview leaves nothing behind.
    assert scene.free("Black C").new_plates_g == 14

    saved = filament.change_slot(scene.session, OWNER, wanted)
    assert (saved.since, saved.confirmed_prints) == (at("18:00"), [])
    assert scene.amounts("Black A", "Black C") == [(192, 18), (176, 0)]

    # The entry names the running print, and can be undone at once.
    assert saved.event_id is not None
    entry = activity.get_event(scene.session, saved.event_id)
    assert label.id in {item.id for item in entry.items}
    filament.undo(scene.session, OWNER, [saved.event_id])
    assert scene.amounts("Black A", "Black C") == [(192, 0), (176, 14)]


def test_a_change_during_the_print_gives_it_a_second_spool(scene: Scene) -> None:
    """D4, criterion 49, and 50 for a slot that the print doesn't use."""
    scene.start_print("Two-tone label", 1, 2)

    beside = filament.preview_slot_change(
        scene.session, request(scene, 3, "Black C", since="18:10")
    )
    assert beside.prints == []

    preview = filament.preview_slot_change(
        scene.session, request(scene, 1, "Black C", since="18:10")
    )
    assert [one.change for one in preview.prints] == [PrintChange.JOINS]
    [black_c] = [one for one in preview.spools if one.spool.label == "Black C"]
    assert (black_c.before.new_plates_g, black_c.after.new_plates_g) == (Decimal(14), Decimal(0))


def test_emptying_a_slot_from_before_the_print_makes_it_ask(scene: Scene) -> None:
    scene.start_print("Two-tone label", 1, 2)
    preview = filament.preview_slot_change(scene.session, request(scene, 1, since="18:00"))

    assert [(one.change, one.has_unknown_spool) for one in preview.prints] == [
        (PrintChange.ASKS, True)
    ]


def test_a_slot_can_be_set_to_unknown_and_twice_changes_nothing(scene: Scene) -> None:
    scene.report_slots({"channel": 1}, {"channel": 2})
    first = change(scene, 1, content=SlotContent.UNKNOWN)
    again = change(scene, 1, content=SlotContent.UNKNOWN)

    assert (first.changed, again.changed, again.event_id) == (True, False, None)
    # Its time tells it from a slot that nobody ever set.
    assert slot(show(scene), 1).content is SlotContent.UNKNOWN
    assert slot(show(scene), 1).since is not None
    assert slot(show(scene), 2).content is SlotContent.SPOOL


def test_a_time_before_the_last_change_is_refused_with_that_time(scene: Scene) -> None:
    with pytest.raises(InvalidInputError) as refused:
        change(scene, 1, "Black C", since="08:00")

    assert refused.value.code == "before_last_change"


def test_another_start_time_names_the_print_that_it_moves(scene: Scene) -> None:
    scene.load(3, "Black B", "18:05")
    clip = scene.start_print("Test clip", 3)

    saved = change(scene, 3, "Black B", since="18:00")

    assert saved.event_id is not None
    entry = activity.get_event(scene.session, saved.event_id)
    assert entry.facts["moved_attempt_id"] == str(clip.id)
    assert entry.undo.availability == "possible"


def test_the_slots_of_another_printer_are_refused(scene: Scene) -> None:
    with pytest.raises(ConflictError) as refused:
        change(scene, 1, "Black C", printer_id=uuid4())

    assert refused.value.code == "printer_changed"


def test_the_recorded_demo_only_takes_sample_spools_and_has_its_own_present(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The furthest moment counts: at 13 and back at 1, "Just now" is the time of moment 13."""
    follow(monkeypatch, is_demo=True)
    demo = enclosure_scene(session, is_demo=True)
    demo.printer.last_observed_at = at("21:00")
    demo.printer.clock_at = at("17:00")
    demo.add("Own black", 500, is_sample=False)

    with pytest.raises(ConflictError) as refused, session.begin_nested():
        change(demo, 3, "Own black")

    assert refused.value.code == "demo_print_own_spool"

    assert change(demo, 3, "Black C").since == at("21:00")

    with pytest.raises(InvalidInputError):
        change(demo, 3, "Black B", since="21:30")


def test_just_now_on_the_recorded_demo_keeps_the_time_of_saving_too(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    follow(monkeypatch, is_demo=True)
    demo = enclosure_scene(session, is_demo=True)
    demo.printer.last_observed_at = at("21:00")
    before = utc_now()

    change(demo, 4, "Black C")

    row = session.scalars(select(SlotInterval).where(SlotInterval.channel == 4)).one()
    assert (row.loaded_from, row.start_given) == (at("21:00"), SlotStart.JUST_NOW)
    assert before <= row.created_at <= utc_now()


# --- A swap that was entered late -----------------------------------------------------------------


def _late(scene: Scene, changed: SlotChanged, to: str) -> LateSwapRequest:
    return LateSwapRequest(
        to_spool_id=scene.spools[to],
        moves=[
            LateSwapMove(
                attempt_id=one.attempt_id,
                settlement_number=one.settlement_number,
                from_spool_id=one.from_spool.id,
            )
            for one in changed.confirmed_prints
        ],
    )


def test_h33_the_grams_of_confirmed_prints_move_in_one_step_with_one_undo(scene: Scene) -> None:
    clip = scene.end(scene.start_print("Test clip", 1))
    label = scene.end(scene.start_print("Label", 1, started="19:00", seen="19:10"), "19:30")
    scene.confirm(clip, {"Black A": "6"})
    scene.confirm(label, {"Black A": "4"})
    changed = change(scene, 1, "Black C", since="18:00")
    assert {one.name for one in changed.confirmed_prints} == {"Test clip", "Label"}

    # The other one is corrected on another device while the question stands there.
    # Its form has Black C by now, and leaving that out is no answer about it (D6, "Spool changed
    # during the print": "Empty isn't allowed: grams, or "Don't know yet"").
    scene.confirm(label, {"Black A": "5"}, corrects=label.settlement_number)
    assert scene.amounts("Black C") == [(176, 0)]

    scene.confirm(label, {"Black A": "5", "Black C": "0"}, corrects=label.settlement_number)
    assert scene.amounts("Black C") == [(176, 14)]

    late = _late(scene, changed, "Black C")
    result = filament.move_late_swap(scene.session, OWNER, late, "move")

    assert (result.moved, result.left_out) == ([clip.id], [label.id])
    assert scene.amounts("Black A", "Black C") == [(187, 13), (170, 8)]
    assert clip.usage_lines[0]["spool_id"] == str(scene.spools["Black C"])

    undone = filament.undo(scene.session, OWNER, result.event_ids)
    assert scene.amounts("Black A", "Black C") == [(181, 7), (176, 14)]
    assert {one.spool.label for one in undone.amounts} == {"Black A", "Black C"}
    assert clip.usage_lines[0]["spool_id"] == str(scene.spools["Black A"])
    # The slot itself stays changed.
    in_slot = slot(show(scene), 1).spool
    assert in_slot is not None and in_slot.label == "Black C"


def test_c52_unknown_grams_move_along_and_stay_unknown(scene: Scene) -> None:
    clip = scene.end(scene.start_print("Test clip", 1))
    scene.confirm(clip, {"Black A": None})
    changed = change(scene, 1, "Black C", since="18:00")
    filament.move_late_swap(scene.session, OWNER, _late(scene, changed, "Black C"), "move")

    assert scene.amounts("Black A", "Black C") == [(192, 18), (176, 0)]
    assert scene.free("Black C").is_upper_bound


def test_a_swap_during_a_confirmed_print_opens_it_again(scene: Scene) -> None:
    clip = scene.end(scene.start_print("Test clip", 1))
    scene.confirm(clip, {"Black A": "6"})

    changed = change(scene, 1, "Black C", since="18:10")

    assert (changed.confirmed_prints, changed.reopened_prints) == ([], [clip.id])
    assert not clip.settlement_complete

    assert changed.event_id is not None
    undone = filament.undo(scene.session, OWNER, [changed.event_id])
    assert clip.settlement_complete

    filament.undo(scene.session, OWNER, undone.event_ids)
    assert not clip.settlement_complete
