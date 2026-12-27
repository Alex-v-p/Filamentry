"""A slot's "Since when" corrected to a later moment (D4, "Slots" and criterion 54).

Black C (176 g) was in slot 1 until Black A (192 g), since 09:00. Test clip printed from slot 1 from
10:00 to 11:00. Then Black A turns out to be in it since 12:00, or since 10:30.
"""

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.filament import service as filament
from filamentry.filament.schemas_slots import (
    LateSwapMove,
    LateSwapRequest,
    PrintChange,
    SlotChanged,
    SlotChangeRequest,
    SlotPreview,
)
from filamentry.printer import attempts, completion, filament_use
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotContent, SlotKind, UsageLine
from tests.filament_scene import Scene, at, empty_scene, follow

pytestmark = pytest.mark.postgres

WITHOUT_A_SPOOL_BEFORE = ["empty", "unknown", "in_another_slot", "used_up", "deleted"]


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)

    return new_scene(session)


def new_scene(session: Session) -> Scene:
    scene = empty_scene(session)
    scene.add("Black A", 192)
    scene.add("Black C", 176)

    return scene


def fill_slot(scene: Scene, before: str = "spool") -> None:
    """Black A in slot 1 since 09:00, after what ``before`` says."""
    if before == "empty":
        scene.load(1, None)
    elif before != "unknown":
        scene.load(1, "Black C")

    scene.load(1, "Black A", "09:00")

    if before == "in_another_slot":
        scene.load(2, "Black C", "09:00")
    elif before in ("used_up", "deleted"):
        spools.retire_spool(scene.session, OWNER, scene.spools["Black C"])

    if before == "deleted":
        spools.delete_spool(scene.session, OWNER, scene.spools["Black C"])


def clip(scene: Scene, *, slot: int = 1, started: str = "10:00", ended: str = "11:00") -> Attempt:
    return scene.end(scene.start_print(f"Clip {started}", slot, started=started, seen=ended), ended)


def confirm(scene: Scene, attempt: Attempt, *lines: tuple[str | None, str | None]) -> None:
    """As the form does it, so with the slot of every line."""
    job_slot = spools.spools_of_print(scene.session, attempt.id)[0].channel
    form = completion.Confirmation(
        lines=tuple(
            UsageLine(
                None if spool is None else scene.spools[spool],
                job_slot,
                None if grams is None else Decimal(grams),
                Provenance.MANUAL,
            )
            for spool, grams in lines
        ),
        corrects=attempt.settlement_number if attempt.usage_confirmed else None,
    )
    completion.confirm(scene.session, OWNER, attempt, form, str(uuid4()))


def request(scene: Scene, since: str | None, *, spool: str | None = "Black A") -> SlotChangeRequest:
    """``since`` None: "I don't know"."""
    return SlotChangeRequest(
        printer_id=scene.printer.id,
        slot_kind=SlotKind.FEEDER,
        channel=1,
        content=SlotContent.EMPTY if spool is None else SlotContent.SPOOL,
        spool_id=None if spool is None else scene.spools[spool],
        since=None if since is None else at(since),
        since_unknown=since is None,
    )


def correct(scene: Scene, since: str | None) -> SlotChanged:
    return filament.change_slot(scene.session, OWNER, request(scene, since))


def preview(scene: Scene, since: str | None) -> SlotPreview:
    return filament.preview_slot_change(scene.session, request(scene, since))


def undo(scene: Scene, *event_ids: UUID | None) -> Sequence[UUID]:
    known = [event_id for event_id in event_ids if event_id is not None]

    return filament.undo(scene.session, OWNER, known).event_ids


def on_spools(scene: Scene) -> list[object]:
    return [scene.free(name).net_g for name in ("Black A", "Black C")]


def in_print(scene: Scene, attempt: Attempt) -> list[str | None]:
    """The spools that the form of the print asks about."""
    names = {spool_id: name for name, spool_id in scene.spools.items()}

    return [
        None if one.spool_id is None else names[one.spool_id]
        for one in spools.spools_of_print(scene.session, attempt.id)
    ]


def booked(scene: Scene, attempt: Attempt) -> dict[str | None, Decimal | None]:
    """The lines of the ledger, which the print has copied."""
    names = {spool_id: name for name, spool_id in scene.spools.items()}
    usage = spools.attempt_usage(scene.session, attempt.id)
    copied = {(line["spool_id"], line["grams"]) for line in attempt.usage_lines}
    assert {
        (
            None if line.spool_id is None else str(line.spool_id),
            None if line.grams is None else format(line.grams.normalize(), "f"),
        )
        for line in usage.lines
    } == copied
    assert attempt.settlement_number == usage.settlement_number
    assert attempt.settlement_complete == usage.complete

    return {
        None if line.spool_id is None else names[line.spool_id]: line.grams for line in usage.lines
    }


def move_grams(scene: Scene, changed: SlotChanged) -> Sequence[UUID]:
    assert changed.grams_can_move_to is not None
    moves = [
        LateSwapMove(
            attempt_id=one.attempt_id,
            settlement_number=one.settlement_number,
            from_spool_id=one.from_spool.id,
            channel=one.channel,
        )
        for one in changed.confirmed_prints
    ]
    late = LateSwapRequest(to_spool_id=changed.grams_can_move_to.id, moves=moves)

    return filament.move_late_swap(scene.session, OWNER, late, str(uuid4())).event_ids


# --- The print was over before Black A went in ----------------------------------------------------


def test_c54_a_confirmed_print_asks_and_changes_nothing_before_the_answer(scene: Scene) -> None:
    fill_slot(scene)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    assert preview(scene, "12:00").confirmed_prints_that_stay == []

    changed = correct(scene, "12:00")

    [asked] = changed.confirmed_prints
    assert (asked.attempt_id, asked.from_spool.label) == (print_.id, "Black A")
    assert asked.grams == 9
    assert asked.started_at == at("10:00")
    assert changed.grams_can_move_to is not None
    assert changed.grams_can_move_to.label == "Black C"
    assert on_spools(scene) == [183, 176]

    moved = move_grams(scene, changed)
    assert on_spools(scene) == [192, 167]
    assert booked(scene, print_) == {"Black C": 9}

    undo(scene, *moved)
    assert on_spools(scene) == [183, 176]


def test_c54_leaving_it_is_final_for_this_change(scene: Scene) -> None:
    fill_slot(scene)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    correct(scene, "12:00")

    assert not correct(scene, "12:00").changed
    assert correct(scene, "12:30").confirmed_prints == []

    assert on_spools(scene) == [183, 176]
    assert booked(scene, print_) == {"Black A": 9}


def test_unknown_grams_move_along(scene: Scene) -> None:
    fill_slot(scene)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", None))

    move_grams(scene, correct(scene, "12:00"))

    assert booked(scene, print_) == {"Black C": None}
    assert not scene.free("Black A").is_upper_bound
    assert scene.free("Black C").is_upper_bound


@pytest.mark.parametrize("before", WITHOUT_A_SPOOL_BEFORE)
def test_c54_a_confirmed_print_stays_when_no_other_spool_can_be_it(
    scene: Scene, before: str
) -> None:
    fill_slot(scene, before)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))

    [stays] = preview(scene, "12:00").confirmed_prints_that_stay
    assert (stays.attempt_id, stays.from_spool.label) == (print_.id, "Black A")
    assert stays.grams == 9

    changed = correct(scene, "12:00")
    assert (changed.confirmed_prints, changed.grams_can_move_to) == ([], None)
    assert changed.reopened_prints == []
    assert booked(scene, print_) == {"Black A": 9}
    assert print_.settlement_complete


@pytest.mark.parametrize("is_running", [True, False], ids=["running", "unconfirmed"])
def test_c54_an_unconfirmed_print_goes_to_the_spool_from_before(
    scene: Scene, is_running: bool
) -> None:
    fill_slot(scene)
    print_ = (
        scene.start_print("Test clip", 1, started="10:00", seen="11:00")
        if is_running
        else clip(scene)
    )
    assert in_print(scene, print_) == ["Black A"]

    # The one that still runs has both, because Black A went in during it.
    [shown] = preview(scene, "12:00").prints
    assert shown.change is (PrintChange.JOINS if is_running else PrintChange.MOVES)

    changed = correct(scene, "12:00")
    corrected = ["Black C", "Black A"] if is_running else ["Black C"]
    assert in_print(scene, print_) == corrected
    assert changed.confirmed_prints == []

    put_back = undo(scene, changed.event_id)
    assert in_print(scene, print_) == ["Black A"]
    undo(scene, *put_back)
    assert in_print(scene, print_) == corrected


@pytest.mark.parametrize("before", WITHOUT_A_SPOOL_BEFORE)
def test_c54_an_unconfirmed_print_loses_its_spool_and_asks(scene: Scene, before: str) -> None:
    fill_slot(scene, before)
    print_ = clip(scene)

    [shown] = preview(scene, "12:00").prints
    assert (shown.change, shown.has_unknown_spool) == (PrintChange.ASKS, True)

    correct(scene, "12:00")
    assert in_print(scene, print_) == [None]


def test_a_spool_that_left_later_was_there_until_then(scene: Scene) -> None:
    """Black C went to slot 2 at 10:30: from then on nobody knows what was in slot 1."""
    fill_slot(scene)
    scene.load(2, "Black C", "10:30")
    early = clip(scene, started="09:30", ended="10:00")
    late = clip(scene, started="10:40", ended="11:00")
    confirm(scene, early, ("Black A", "4"))
    confirm(scene, late, ("Black A", "5"))

    assert [one.attempt_id for one in preview(scene, "12:00").confirmed_prints_that_stay] == [
        late.id
    ]
    assert [one.attempt_id for one in correct(scene, "12:00").confirmed_prints] == [early.id]


def test_only_prints_between_the_two_moments_from_that_slot_come_back(scene: Scene) -> None:
    fill_slot(scene)
    before = clip(scene, started="08:10", ended="08:40")
    confirm(scene, before, ("Black A", "1"))
    other_slot = clip(scene, slot=3, started="09:10", ended="09:40")
    confirm(scene, other_slot, ("Black A", "2"))
    after = clip(scene, started="12:10", ended="12:40")
    confirm(scene, after, ("Black A", "3"))
    between = clip(scene)
    confirm(scene, between, ("Black A", "9"))

    assert [one.attempt_id for one in correct(scene, "12:00").confirmed_prints] == [between.id]


def test_i_dont_know_since_when_asks_nothing_about_confirmed_prints(scene: Scene) -> None:
    """Nothing says that it was Black C then."""
    fill_slot(scene)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))

    assert len(preview(scene, None).confirmed_prints_that_stay) == 1
    assert correct(scene, None).confirmed_prints == []


# --- Black A went in during the print -------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "corrected"),
    [
        ("spool", ["Black C", "Black A"]),
        *((before, ["Black A", None]) for before in WITHOUT_A_SPOOL_BEFORE),
    ],
)
def test_the_spool_from_before_joins_an_unconfirmed_print(
    scene: Scene, before: str, corrected: list[str | None]
) -> None:
    fill_slot(scene, before)
    print_ = clip(scene)
    assert [one.change for one in preview(scene, "10:30").prints] == [PrintChange.JOINS]

    changed = correct(scene, "10:30")
    assert in_print(scene, print_) == corrected
    assert scene.free("Black A").new_plates_g == 0

    undo(scene, changed.event_id)
    assert in_print(scene, print_) == ["Black A"]


@pytest.mark.parametrize(
    ("before", "joins"),
    [("spool", "Black C"), *((before, None) for before in WITHOUT_A_SPOOL_BEFORE)],
)
def test_the_spool_from_before_opens_a_confirmed_print_again(
    scene: Scene, before: str, joins: str | None
) -> None:
    fill_slot(scene, before)
    # On the shelf, so it may be the unknown one.
    scene.add("Black D", 100)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))

    changed = correct(scene, "10:30")
    assert (changed.confirmed_prints, changed.reopened_prints) == ([], [print_.id])
    assert booked(scene, print_) == {"Black A": 9, joins: None}
    assert not print_.settlement_complete
    assert scene.free("Black A").net_g == 183
    assert scene.free(joins or "Black D").new_plates_g == 0

    put_back = undo(scene, changed.event_id)
    assert booked(scene, print_) == {"Black A": 9}
    assert print_.settlement_complete
    assert scene.free("Black D").new_plates_g == 100

    undo(scene, *put_back)
    assert booked(scene, print_) == {"Black A": 9, joins: None}

    confirm(scene, print_, ("Black A", "6"), (joins, "3" if joins else "0"))
    assert print_.settlement_complete


def test_a_print_logged_by_hand_opens_again_and_stays_open(scene: Scene) -> None:
    """Also after the worker told about it again: its slot follows from where Black A was."""
    fill_slot(scene)
    print_ = attempts.log(
        scene.session,
        OWNER,
        NewAttempt(
            AttemptState.SUCCEEDED,
            name="Desk hook",
            printer_id=scene.printer.id,
            started_at=at("10:00"),
            ended_at=at("11:00"),
            form=completion.Confirmation(
                lines=(UsageLine(scene.spools["Black A"], 1, Decimal(9), Provenance.MANUAL),)
            ),
        ),
    )
    assert booked(scene, print_) == {"Black A": 9}

    assert correct(scene, "10:30").reopened_prints == [print_.id]
    filament_use.report_open_prints(scene.session)
    filament_use.read_open_usage(scene.session)
    assert booked(scene, print_) == {"Black A": 9, "Black C": None}

    [asked] = correct(scene, "12:00").confirmed_prints
    assert asked.attempt_id == print_.id
    assert booked(scene, print_) == {"Black A": 9}


def test_grams_that_were_confirmed_since_survive_the_undo(scene: Scene) -> None:
    fill_slot(scene)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    changed = correct(scene, "10:30")
    confirm(scene, print_, ("Black A", "6"), ("Black C", "3"))

    undo(scene, changed.event_id)

    assert booked(scene, print_) == {"Black A": 6, "Black C": 3}


def test_a_newer_start_goes_by_what_the_slot_says_then(scene: Scene) -> None:
    fill_slot(scene)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    correct(scene, "10:30")

    # Still during the print, so the line of Black C stays.
    assert correct(scene, "10:40").reopened_prints == []
    assert booked(scene, print_) == {"Black A": 9, "Black C": None}

    # After it: Black A can't have been in it, and the 9 g can move as a whole.
    after = correct(scene, "12:00")
    assert booked(scene, print_) == {"Black A": 9}
    move_grams(scene, after)
    assert booked(scene, print_) == {"Black C": 9}


def test_back_to_the_first_start_takes_the_open_line_away(scene: Scene) -> None:
    fill_slot(scene)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    correct(scene, "10:30")

    back = correct(scene, "09:00")
    assert (back.confirmed_prints, back.reopened_prints) == ([], [])
    assert booked(scene, print_) == {"Black A": 9}

    undo(scene, back.event_id)
    assert booked(scene, print_) == {"Black A": 9, "Black C": None}


def test_a_confirmed_print_from_another_slot_stays_closed(scene: Scene) -> None:
    fill_slot(scene)
    print_ = clip(scene, slot=3)
    confirm(scene, print_, ("Black A", "9"))

    assert correct(scene, "10:30").reopened_prints == []
    assert booked(scene, print_) == {"Black A": 9}


# --- Another content from before a confirmed print ------------------------------------------------


@pytest.mark.parametrize("change", ["emptied", "unknown", "moved"])
def test_confirmed_prints_that_stay_are_told_before_saving(scene: Scene, change: str) -> None:
    fill_slot(scene)
    first, second = clip(scene), clip(scene, started="11:10", ended="11:40")
    confirm(scene, first, ("Black A", "9"))
    confirm(scene, second, ("Black A", "4"))
    during = clip(scene, started="09:10", ended="09:50")
    confirm(scene, during, ("Black A", "2"))

    if change == "moved":
        wanted = SlotChangeRequest(
            printer_id=scene.printer.id,
            slot_kind=SlotKind.FEEDER,
            channel=4,
            content=SlotContent.SPOOL,
            spool_id=scene.spools["Black A"],
            since=at("09:30"),
            move=True,
        )
    else:
        wanted = request(scene, "09:30", spool=None)

        if change == "unknown":
            wanted = wanted.model_copy(update={"content": SlotContent.UNKNOWN})

    shown = filament.preview_slot_change(scene.session, wanted)
    assert [one.attempt_id for one in shown.confirmed_prints_that_stay] == [first.id, second.id]

    changed = filament.change_slot(scene.session, OWNER, wanted)
    assert changed.confirmed_prints == []
    # Of the print that was going on at 09:30 nobody knows the second spool (D6, route 37).
    assert changed.reopened_prints == ([during.id] if change == "unknown" else [])
    assert booked(scene, first) == {"Black A": 9}


def test_another_spool_asks_after_saving_and_says_nothing_before(scene: Scene) -> None:
    fill_slot(scene)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    swap = request(scene, "09:30", spool="Black C")

    assert filament.preview_slot_change(scene.session, swap).confirmed_prints_that_stay == []
    changed = filament.change_slot(scene.session, OWNER, swap)
    assert [one.attempt_id for one in changed.confirmed_prints] == [print_.id]
    assert changed.grams_can_move_to is not None
    assert changed.grams_can_move_to.label == "Black C"
