"""Weighing: the question, the preview and the save (G7, G8; T4.3, T7, C3 to C6, C28, C34, C47)."""

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.filament import service as filament
from filamentry.filament.schemas_weighing import (
    WeighPreview,
    WeighQuestion,
    WeighRequest,
    WeighResult,
)
from filamentry.printer import attempts
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState, PrinterStatus
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.free_filament_types import AmountCertainty
from filamentry.spools.history_contracts import NotCountedReason
from filamentry.spools.print_contracts import NotMeasuredReason
from tests.filament_scene import Scene, at, enclosure_scene, follow

pytestmark = pytest.mark.postgres

RUNNING, MEASURED, UNCONFIRMED, HEAVIER, SHORT = (
    WeighQuestion.PRINT_RUNNING,
    WeighQuestion.MEASURED_PRINT,
    WeighQuestion.UNCONFIRMED_PRINTS,
    WeighQuestion.HEAVIER,
    WeighQuestion.SHORT,
)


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


def ask(scene: Scene, spool: str, gross_g: str | int | None, **answers: object) -> WeighPreview:
    request = WeighRequest.model_validate({"gross_g": gross_g, **answers})

    return filament.preview_weighing(scene.session, scene.spools[spool], request)


def save(scene: Scene, spool: str, gross_g: str | int | None, **answers: object) -> WeighResult:
    request = WeighRequest.model_validate({"gross_g": gross_g, **answers})

    return filament.save_weighing(scene.session, OWNER, scene.spools[spool], request, str(uuid4()))


def changed(scene: Scene, spool: str, gross_g: int, **answers: object) -> WeighQuestion:
    """The other question that the save comes back with."""
    with pytest.raises(ConflictError) as refused, scene.session.begin_nested():
        save(scene, spool, gross_g, **answers)

    assert refused.value.code == "question_changed"

    return WeighQuestion(refused.value.context["preview"]["question"])


def weighings(scene: Scene) -> int:
    _, total = activity.list_events(
        scene.session, ActivityFilter(actions=("spool.weighed",)), limit=1
    )

    return total


def net(scene: Scene, spool: str) -> object:
    return scene.free(spool).net_g


# --- Without a print ------------------------------------------------------------------------------


def test_c3_the_preview_says_what_saving_does_and_stores_nothing(scene: Scene) -> None:
    before = weighings(scene)
    preview = ask(scene, "Black B", 356)

    assert preview.question is None and preview.after is not None
    assert (preview.reading_net_g, preview.delta_g) == (Decimal(155), Decimal(-3))
    assert (preview.after.free_g, preview.before.free_g) == (Decimal(5), Decimal(8))
    assert (weighings(scene), net(scene, "Black B")) == (before, 158)

    saved = save(scene, "Black B", 356)
    assert (saved.after, saved.delta_g) == (preview.after, preview.delta_g)
    assert (weighings(scene), net(scene, "Black B")) == (before + 1, 155)


def test_c4_less_than_the_empty_spool_can_not_be_saved(scene: Scene) -> None:
    preview = ask(scene, "Black B", 180)

    assert preview.question is WeighQuestion.BELOW_EMPTY
    assert (preview.below_empty_by_g, preview.after) == (Decimal(21), None)

    with pytest.raises(InvalidInputError) as refused:
        save(scene, "Black B", 180)

    assert refused.value.code == "below_empty_weight"


def test_c5_much_heavier_asks_first(scene: Scene) -> None:
    assert ask(scene, "Black B", 559).question is HEAVIER
    assert changed(scene, "Black B", 559) is HEAVIER

    save(scene, "Black B", 559, heavier_is_right=True)
    assert net(scene, "Black B") == 358


def test_a_gain_of_5_g_is_drift(scene: Scene) -> None:
    assert ask(scene, "Black B", 364).question is None
    assert ask(scene, "Black B", "364.01").question is HEAVIER


def test_c5_too_little_for_the_plan_is_only_a_note(scene: Scene) -> None:
    preview = ask(scene, "Black B", 339)
    assert preview.question is SHORT and preview.after is not None
    assert (preview.after.net_g, preview.after.short_g) == (Decimal(138), Decimal(12))

    assert save(scene, "Black B", 339).after.short_g == 12


def test_an_open_empty_weight_keeps_the_weighing_without_counting_it(scene: Scene) -> None:
    scene.add("Sage 1", None)
    saved = save(scene, "Sage 1", 640)

    assert saved.not_counted is NotCountedReason.EMPTY_WEIGHT_UNKNOWN
    assert saved.after.net_g is None


def test_a_typed_amount_is_rough_and_a_wrong_number_is_corrected(scene: Scene) -> None:
    saved = save(scene, "Black B", None, stated_net_g=170, corrects_amount=True, note="Typo")
    assert saved.after.certainty is AmountCertainty.ROUGH

    entry = activity.get_event(scene.session, saved.event_id)
    assert entry.action == "ledger.adjusted"


# --- A print is using it --------------------------------------------------------------------------


def test_a_running_print_needs_an_answer(scene: Scene) -> None:
    label = scene.start_print("Two-tone label", 1, 2)
    scene.report_status(PrinterStatus.PRINTING)
    preview = ask(scene, "Black A", 388)

    assert preview.question is RUNNING
    [asked] = preview.prints
    assert (asked.attempt_id, asked.is_certain, asked.can_have_ended) == (label.id, True, False)
    assert changed(scene, "Black A", 388) is RUNNING


@pytest.mark.parametrize(
    ("answer", "net_g", "is_at_most", "new_plates_g"),
    [
        (WeighedWhen.BEFORE, 188, False, 0),
        (WeighedWhen.AFTER_START, 188, True, 0),
        (WeighedWhen.AFTER_END, 188, False, 14),
        (WeighedWhen.NOT_SURE, 192, True, 0),
    ],
)
def test_what_each_answer_does(
    scene: Scene, answer: WeighedWhen, net_g: int, is_at_most: bool, new_plates_g: int
) -> None:
    """D4, "After weighing during a print". The status isn't fresh, so it can have ended."""
    label = scene.start_print("Two-tone label", 1, 2)

    saved = save(
        scene, "Black A", 388, when=answer, seen_question=RUNNING, seen_attempt_id=label.id
    )

    assert saved.after.net_g == net_g and saved.after.is_upper_bound is is_at_most
    assert saved.after.new_plates_g == new_plates_g
    assert (saved.not_counted is not None) is (answer is WeighedWhen.NOT_SURE)


@pytest.mark.parametrize(
    ("again", "is_at_most", "new_plates_g"),
    [(WeighedWhen.AFTER_END, False, 13), (WeighedWhen.AFTER_START, True, 0)],
)
def test_after_it_ended_is_asked_again_at_the_next_weighing(
    scene: Scene, again: WeighedWhen, is_at_most: bool, new_plates_g: int
) -> None:
    """Nobody knows the end yet, and the answer was about the first weighing only."""
    label = scene.start_print("Two-tone label", 1, 2)
    save(scene, "Black A", 388, when=WeighedWhen.AFTER_END, seen_attempt_id=label.id)

    preview = ask(scene, "Black A", 387)
    assert preview.question is RUNNING
    [asked] = preview.prints
    assert (asked.attempt_id, asked.is_certain, asked.can_have_ended) == (label.id, True, True)
    assert changed(scene, "Black A", 387) is RUNNING
    assert scene.free("Black A").new_plates_g == 14

    after = save(scene, "Black A", 387, when=again, seen_attempt_id=label.id).after
    assert after.net_g == 187 and after.is_upper_bound is is_at_most
    assert after.new_plates_g == new_plates_g


def test_after_it_ended_is_asked_again_for_a_spool_that_may_be_in_use(scene: Scene) -> None:
    clip = scene.start_print("Test clip", 4)
    save(scene, "Black B", 356, when=WeighedWhen.AFTER_END, seen_attempt_id=clip.id)

    preview = ask(scene, "Black B", 355)
    assert preview.question is RUNNING
    assert [(one.attempt_id, one.is_certain) for one in preview.prints] == [(clip.id, False)]


def test_after_it_ended_is_not_asked_again_once_the_print_has_ended(scene: Scene) -> None:
    label = scene.start_print("Two-tone label", 1, 2)
    save(scene, "Black A", 388, when=WeighedWhen.AFTER_END, seen_attempt_id=label.id)
    scene.end(label)

    assert ask(scene, "Black A", 387).question is None


def test_after_it_ended_is_no_answer_while_the_printer_says_it_prints(scene: Scene) -> None:
    label = scene.start_print("Two-tone label", 1, 2)
    scene.report_status(PrinterStatus.PRINTING)

    answers = {"when": WeighedWhen.AFTER_END, "seen_attempt_id": label.id}
    assert changed(scene, "Black A", 388, seen_question=RUNNING, **answers) is RUNNING


def test_after_an_answer_the_next_question_is_looked_at(scene: Scene) -> None:
    label = scene.start_print("Two-tone label", 1, 2)
    answers = {"when": WeighedWhen.BEFORE, "seen_attempt_id": label.id}

    assert ask(scene, "Black A", 588, **answers).question is HEAVIER
    # Nobody is sure, so the old amount stays and there is nothing more to ask.
    unsure = {**answers, "when": WeighedWhen.NOT_SURE}
    assert ask(scene, "Black A", 588, **unsure).question is None


def test_a_spool_that_may_be_in_use_gets_the_same_question(scene: Scene) -> None:
    scene.start_print("Test clip", 4)
    preview = ask(scene, "Black B", 356)

    assert preview.question is RUNNING
    assert [one.is_certain for one in preview.prints] == [False]


def test_a_print_of_the_plan_on_another_spool_asks_nothing_here(scene: Scene) -> None:
    scene.load(3, "Black C", "08:06")
    scene.start_print("Plate 01", 3, run="Plate 01")

    assert ask(scene, "Black A", 391).question is None


# --- An ended print that isn't confirmed ----------------------------------------------------------


def test_c6_yes_saves_the_print_too_and_no_only_the_weighing(
    scene: Scene, plate_06: Attempt
) -> None:
    preview = ask(scene, "Black B", 315)
    assert (preview.question, preview.used_g) == (MEASURED, Decimal(44))
    assert preview.after is not None
    assert (preview.after.net_g, preview.after.listed_g) == (Decimal(114), Decimal(0))

    no = {"seen_question": MEASURED, "seen_attempt_id": plate_06.id, "use_for_print": False}
    after_no = ask(scene, "Black B", 315, **no)
    assert after_no.after is not None
    # C27: the 150 g stays listed and doesn't count.
    assert (after_no.after.free_g, after_no.after.listed_g) == (Decimal(114), Decimal(150))

    saved = save(scene, "Black B", 315, **{**no, "use_for_print": True})
    assert saved.saved_with is not None
    assert (saved.saved_with.used_g, saved.saved_with.is_complete) == (Decimal(44), True)
    assert (saved.after.net_g, saved.after.listed_g) == (Decimal(114), Decimal(0))


@pytest.mark.parametrize("entry", ["spool.weighed", "ledger.consumed"])
def test_undo_of_yes_stays_possible_after_a_newer_weighing(
    scene: Scene, plate_06: Attempt, entry: str
) -> None:
    yes = {"seen_question": MEASURED, "seen_attempt_id": plate_06.id, "use_for_print": True}
    save(scene, "Black B", 315, **yes)
    [first], _ = activity.list_events(scene.session, ActivityFilter(actions=(entry,)), limit=1)
    save(scene, "Black B", 310)

    undone = filament.undo(scene.session, OWNER, [first.id])

    # The newer weighing still counts, and the print waits to be confirmed again.
    assert net(scene, "Black B") == 109
    assert not plate_06.usage_confirmed
    # The ledger keeps the use and its reversal, which add up to nothing.
    ledger = spools.explain_balance(scene.session, scene.spools["Black B"])
    assert sum(step.grams or 0 for step in ledger.contained) == 0

    filament.undo(scene.session, OWNER, undone.event_ids[:1])

    assert net(scene, "Black B") == 109
    assert plate_06.usage_confirmed


def test_undo_of_yes_waits_for_the_undo_of_its_correction(scene: Scene, plate_06: Attempt) -> None:
    yes = {"seen_question": MEASURED, "seen_attempt_id": plate_06.id, "use_for_print": True}
    saved = save(scene, "Black B", 315, **yes)
    save(scene, "Black B", None, stated_net_g=100, corrects_amount=True)

    with pytest.raises(ConflictError) as refused:
        filament.undo(scene.session, OWNER, [saved.event_id])

    assert refused.value.code == "cannot_be_undone"
    assert refused.value.context["reason"] == "corrected"


def test_an_empty_weight_saved_with_yes_stays_for_the_newer_weighing(
    scene: Scene, plate_06: Attempt
) -> None:
    yes = {"seen_question": MEASURED, "seen_attempt_id": plate_06.id, "use_for_print": True}
    saved = save(scene, "Black B", 315, tare_g=195, **yes)
    save(scene, "Black B", 310)

    filament.undo(scene.session, OWNER, [saved.event_id])

    details = spools.get_spool(scene.session, scene.spools["Black B"])
    assert (details.saved_tare_g, details.stock.net_g) == (Decimal(195), Decimal(115))


def test_t7_confirming_the_same_print_again_changes_nothing(
    scene: Scene, plate_06: Attempt
) -> None:
    save(
        scene,
        "Black B",
        315,
        seen_question=MEASURED,
        seen_attempt_id=plate_06.id,
        use_for_print=True,
    )
    number = plate_06.settlement_number
    lines = list(plate_06.usage_lines)

    scene.confirm(plate_06, {"Black B": "44"}, corrects=number)

    assert net(scene, "Black B") == 114
    assert [line["grams"] for line in plate_06.usage_lines] == [line["grams"] for line in lines]


@pytest.mark.parametrize("names_the_print", [True, False])
def test_yes_completes_a_print_of_which_only_this_spool_was_open(
    scene: Scene, names_the_print: bool
) -> None:
    label = scene.end(scene.start_print("Two-tone label", 1, 2))
    scene.confirm(label, {"Black A": "9", "White": None})

    preview = ask(scene, "White", 780)
    assert (preview.question, preview.used_g) == (MEASURED, Decimal(6))
    assert [(one.attempt_id, one.name) for one in preview.prints] == [(label.id, "Two-tone label")]

    named = {"seen_attempt_id": label.id} if names_the_print else {}
    saved = save(scene, "White", 780, seen_question=MEASURED, use_for_print=True, **named)
    assert saved.saved_with is not None
    assert (saved.saved_with.used_g, saved.saved_with.is_complete) == (Decimal(6), True)
    assert sorted(str(line["grams"]) for line in label.usage_lines) == ["6", "9"]


def test_yes_never_saves_the_weighing_alone_when_nobody_knows_which_print(
    scene: Scene, plate_06: Attempt
) -> None:
    scene.confirm(plate_06, {"Black B": "40"})
    before = weighings(scene)

    with pytest.raises(ConflictError) as refused, scene.session.begin_nested():
        save(scene, "Black B", 315, seen_question=MEASURED, use_for_print=True)

    assert refused.value.code == "print_not_measured"
    assert weighings(scene) == before


def test_c7_no_and_the_grams_later_leave_the_amount(scene: Scene, plate_06: Attempt) -> None:
    save(scene, "Black B", 315, seen_question=MEASURED, use_for_print=False)
    assert not plate_06.usage_confirmed

    scene.confirm(plate_06, {"Black B": "44"})
    assert net(scene, "Black B") == 114


def test_c23_after_a_rough_amount_the_difference_belongs_to_no_print(scene: Scene) -> None:
    scene.add("Black E", 500, rough=True)
    scene.load(1, "Black E", "08:06")
    hook = scene.end(scene.start_print("Desk hook", 1))
    preview = ask(scene, "Black E", 500, tare_g=200)

    assert (preview.question, preview.used_g) == (UNCONFIRMED, None)
    assert preview.before.certainty is AmountCertainty.ROUGH
    assert changed(scene, "Black E", 500, tare_g=200) is UNCONFIRMED

    # The page has to say which prints it named.
    assert changed(scene, "Black E", 500, tare_g=200, seen_question=UNCONFIRMED) is UNCONFIRMED

    seen = {"seen_question": UNCONFIRMED, "seen_attempt_ids": [hook.id]}
    saved = save(scene, "Black E", 500, tare_g=200, **seen)
    assert (saved.after.net_g, saved.saved_with) == (Decimal(300), None)
    assert not hook.usage_confirmed


def test_an_unknown_result_is_never_confirmed_from_here(scene: Scene) -> None:
    scene.end(scene.start_print("Hook", 1), state=AttemptState.ENDED_UNKNOWN)
    preview = ask(scene, "Black A", 383)

    assert preview.question is UNCONFIRMED
    assert [one.result_known for one in preview.prints] == [False]


def test_a_print_that_may_be_the_same_as_another_is_never_confirmed_from_here(
    scene: Scene, plate_06: Attempt
) -> None:
    """The final change of D4: "Save weight and use" never while that question is open."""
    log_same_print(scene)
    preview = ask(scene, "Black B", 315)

    assert preview.question is UNCONFIRMED
    assert preview.prints[0].same_print_open

    answers = {"seen_question": MEASURED, "use_for_print": True, "seen_attempt_id": plate_06.id}
    assert changed(scene, "Black B", 315, **answers) is UNCONFIRMED
    assert not plate_06.usage_confirmed


def log_same_print(scene: Scene) -> None:
    logged = NewAttempt(
        AttemptState.FAILED, name="Hood", started_at=at("18:05"), ended_at=at("18:35")
    )
    attempts.log(scene.session, OWNER, logged)


# --- What changed while the drawer was open -------------------------------------------------------


def test_a_print_that_started_meanwhile_is_asked_about_and_nothing_is_saved(scene: Scene) -> None:
    before = weighings(scene)
    assert ask(scene, "Black A", 388).question is None
    scene.start_print("Two-tone label", 1, 2)

    assert changed(scene, "Black A", 388) is RUNNING
    assert weighings(scene) == before


def test_an_ended_print_that_the_page_did_not_show_comes_before_a_later_question(
    scene: Scene,
) -> None:
    scene.load(1, "Black B", "08:06")
    assert ask(scene, "Black B", 559).question is HEAVIER
    clip = scene.end(scene.start_print("Clip", 1))

    answers = {"seen_question": HEAVIER, "heavier_is_right": True}
    assert changed(scene, "Black B", 559, **answers) is UNCONFIRMED

    save(scene, "Black B", 559, **answers, seen_attempt_ids=[clip.id])
    assert net(scene, "Black B") == 358


def test_a_print_that_ended_meanwhile_gets_the_question_of_an_ended_one(scene: Scene) -> None:
    label = scene.start_print("Hook", 1)
    answers = {"when": WeighedWhen.AFTER_START, "seen_question": RUNNING}
    assert ask(scene, "Black A", 388, **answers).question is None

    scene.end(label)
    assert changed(scene, "Black A", 388, **answers) is MEASURED


def test_confirmed_on_another_device_saves_the_weighing_alone_and_says_so(
    scene: Scene, plate_06: Attempt
) -> None:
    scene.confirm(plate_06, {"Black B": "40"})
    saved = save(
        scene,
        "Black B",
        315,
        seen_question=MEASURED,
        seen_attempt_id=plate_06.id,
        use_for_print=True,
    )

    assert saved.saved_with is not None
    assert (saved.saved_with.name, saved.saved_with.used_g) == ("Front hood and grille", None)
    assert net(scene, "Black B") == 114
    assert plate_06.usage_lines[0]["grams"] == "40"


def test_an_answer_about_another_print_counts_for_nothing(scene: Scene, plate_06: Attempt) -> None:
    answers = {"seen_question": MEASURED, "use_for_print": True, "seen_attempt_id": uuid4()}

    assert changed(scene, "Black B", 315, **answers) is MEASURED


# --- From the form of a print ---------------------------------------------------------------------


def test_c47_from_its_form_the_weighing_says_the_grams_and_confirms_nothing(
    scene: Scene, plate_06: Attempt
) -> None:
    preview = ask(scene, "Black B", 315, for_attempt_id=plate_06.id)
    assert preview.question is None and preview.measures is not None
    assert (preview.measures.used_g, preview.measures.reason) == (Decimal(44), None)

    saved = save(scene, "Black B", 315, for_attempt_id=plate_06.id)
    assert saved.measures == preview.measures and saved.saved_with is None
    assert net(scene, "Black B") == 114 and scene.free("Black B").listed_g == 150
    assert not plate_06.usage_confirmed


def test_c47_the_form_hears_why_a_weighing_says_nothing(scene: Scene) -> None:
    scene.add("Black E", 500, rough=True)
    scene.load(1, "Black E", "08:06")
    hook = scene.end(scene.start_print("Desk hook", 1))
    preview = ask(scene, "Black E", 500, tare_g=200, for_attempt_id=hook.id)

    assert preview.measures is not None
    assert preview.measures.reason is NotMeasuredReason.ROUGH


def test_a_weighing_from_a_form_never_saves_that_print(scene: Scene, plate_06: Attempt) -> None:
    with pytest.raises(InvalidInputError) as refused:
        save(scene, "Black B", 315, for_attempt_id=plate_06.id, use_for_print=True)

    assert refused.value.code == "print_has_a_form"


def test_c48_what_a_print_had_used_by_a_weighing_during_it(scene: Scene) -> None:
    """The question of D6: it had used 4 g by then, and 5 g more after it leaves 183 g."""
    label = scene.start_print("Two-tone label", 1, 2)
    save(scene, "Black A", 388, when=WeighedWhen.AFTER_START)
    # Weighed today, so it ends after that.
    label.state = AttemptState.SUCCEEDED

    assert spools.used_before_weighing(scene.session, label.id, scene.spools["Black A"]) == 4


# --- Sample spools --------------------------------------------------------------------------------


def test_a_sample_spool_is_weighed_at_the_furthest_moment_of_the_recording(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D9, criterion 43: at 18:16 the label was printing, whatever day it is now."""
    follow(monkeypatch, is_demo=True)
    demo = enclosure_scene(session, is_demo=True)
    label = demo.start_print("Two-tone label", 1, 2)

    assert ask(demo, "Black A", 388).question is RUNNING
    save(demo, "Black A", 388, when=WeighedWhen.AFTER_START)

    demo.printer.last_observed_at = at("18:40")
    demo.end(label)
    # The end lies after the weighing, so the print still holds Black A.
    assert demo.free("Black A").new_plates_g == 0


# --- Which spool first ----------------------------------------------------------------------------


def test_the_spool_of_the_last_print_goes_first_and_then_what_needs_it(scene: Scene) -> None:
    def suggested(*weighed: UUID, is_next: bool = False) -> str | None:
        found = filament.spool_to_weigh(scene.session, weighed=weighed, is_next=is_next).spool

        return None if found is None else found.label

    assert suggested() is None

    scene.add("Sage 1", None)
    scene.add("Aqua", None)
    # Equally unknown: by name.
    assert suggested() == "Aqua"

    scene.end(scene.start_print("Two-tone label", 2, 1))
    assert suggested() == "Black A"

    save(scene, "Black A", 383, seen_question=MEASURED, use_for_print=True)
    assert suggested() == "White"

    assert suggested(is_next=True) == "Aqua"
    assert suggested(scene.spools["Aqua"], is_next=True) == "Sage 1"
