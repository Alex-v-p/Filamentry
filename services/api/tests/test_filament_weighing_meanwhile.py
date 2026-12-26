"""The print went on while the drawer was open: an answer about it still counts (D4, "The situation
changed while the drawer was open", criterion 57).

Black E has 138 g and Test clip prints from it. The owner puts it on the scale, 135 g, and says how
that lies to the print. Before Save, the print ends or is confirmed on another device.
"""

from collections.abc import Callable
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.core.signals import Provenance
from filamentry.filament.schemas_weighing import WeighQuestion, WeighResult
from filamentry.printer import completion
from filamentry.printer.contracts import OwnerResult
from filamentry.printer.models import Attempt
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.contracts import UsageLine
from tests.filament_scene import Scene, empty_scene, follow
from tests.test_filament_weighing import ask, save

pytestmark = pytest.mark.postgres

BEFORE, AFTER_START, AFTER_END, NOT_SURE = (
    WeighedWhen.BEFORE,
    WeighedWhen.AFTER_START,
    WeighedWhen.AFTER_END,
    WeighedWhen.NOT_SURE,
)
# What is left, whether that is "at most", and what new plates get.
type Figures = tuple[int, bool, int]


@pytest.fixture(params=[False, True], ids=["own", "demo"])
def scene(
    request: pytest.FixtureRequest, session: Session, monkeypatch: pytest.MonkeyPatch
) -> Scene:
    follow(monkeypatch, is_demo=request.param)
    scene = empty_scene(session, is_demo=request.param)
    scene.add("Black E", 138)
    scene.load(1, "Black E")

    return scene


@pytest.fixture
def clip(scene: Scene) -> Attempt:
    return scene.start_print("Test clip", 1, started="18:01", seen="18:16")


def confirmed(grams: str | None) -> Callable[[Scene, Attempt], None]:
    def confirm(scene: Scene, clip: Attempt) -> None:
        scene.end(clip, "18:16")
        scene.confirm(clip, {"Black E": grams})

    return confirm


def ended(scene: Scene, clip: Attempt) -> None:
    scene.end(clip, "18:16")


def weigh(scene: Scene, clip: Attempt, when: WeighedWhen | None) -> WeighResult:
    """Save, with what the drawer showed while the print was running."""
    return save(
        scene,
        "Black E",
        335,
        when=when,
        seen_question=WeighQuestion.PRINT_RUNNING,
        seen_attempt_id=clip.id,
        seen_attempt_ids=[clip.id],
    )


def figures(scene: Scene) -> tuple[object, bool, object]:
    free = scene.free("Black E")

    return free.net_g, free.is_upper_bound, free.new_plates_g


@pytest.mark.parametrize(
    ("grams", "when", "expected"),
    [
        # "What confirming a print frees": only the total is known.
        ("3", AFTER_START, (135, True, 132)),
        ("3", BEFORE, (132, False, 132)),
        # The weighing alone.
        ("3", AFTER_END, (135, False, 135)),
        ("3", None, (135, False, 135)),
        # Not counted: 138 g less the 3 g.
        ("3", NOT_SURE, (135, False, 135)),
        ("0", AFTER_START, (135, False, 135)),
        # Neither the total nor a part.
        (None, AFTER_START, (135, True, 0)),
        (None, BEFORE, (135, True, 0)),
        (None, NOT_SURE, (138, True, 0)),
        (None, AFTER_END, (135, False, 135)),
    ],
)
def test_c57_an_answer_counts_for_a_print_that_was_confirmed_meanwhile(
    scene: Scene,
    clip: Attempt,
    grams: str | None,
    when: WeighedWhen | None,
    expected: Figures,
) -> None:
    confirmed(grams)(scene, clip)

    saved = weigh(scene, clip, when)

    assert figures(scene) == expected
    assert saved.after.net_g == expected[0]
    assert saved.after.new_plates_g == expected[2]
    assert (saved.not_counted is not None) is (when is NOT_SURE)
    # The message names the print.
    says_so = saved.saved_with is not None and saved.saved_with.used_g is None
    assert says_so is (when is not None)


@pytest.mark.parametrize(
    ("when", "expected"),
    [(AFTER_START, (135, True, 0)), (BEFORE, (135, True, 0)), (NOT_SURE, (138, True, 0))],
)
def test_it_counts_too_when_nobody_knows_the_start(
    scene: Scene, clip: Attempt, when: WeighedWhen, expected: Figures
) -> None:
    clip.joined_late = True
    confirmed(None)(scene, clip)

    weigh(scene, clip, when)

    assert figures(scene) == expected


@pytest.mark.parametrize("start", ["known", "unknown"])
@pytest.mark.parametrize(
    ("when", "expected"),
    [
        (AFTER_START, (135, True, 0)),
        (BEFORE, (135, False, 0)),
        (NOT_SURE, (138, True, 0)),
    ],
)
def test_c57_an_answer_counts_for_a_print_that_ended_meanwhile(
    scene: Scene, clip: Attempt, when: WeighedWhen, expected: Figures, start: str
) -> None:
    """Without the question of an ended print, and it still waits for its grams."""
    clip.joined_late = start == "unknown"
    ended(scene, clip)

    saved = weigh(scene, clip, when)

    assert figures(scene) == expected
    assert saved.saved_with is None
    assert not clip.usage_confirmed


def test_its_form_then_asks_what_came_after_the_weighing(scene: Scene, clip: Attempt) -> None:
    ended(scene, clip)
    weigh(scene, clip, AFTER_START)

    with pytest.raises(ConflictError) as refused, scene.session.begin_nested():
        scene.confirm(clip, {"Black E": "5"})

    assert refused.value.code == "weigh_in_during_print"

    line = UsageLine(
        scene.spools["Black E"], 1, Decimal(5), Provenance.MANUAL, after_weigh_in_g=Decimal(2)
    )
    form = completion.Confirmation(result=OwnerResult.GOOD, lines=(line,))
    completion.confirm(scene.session, OWNER, clip, form, str(uuid4()))
    assert figures(scene) == (133, False, 133)


def test_before_it_started_takes_the_whole_print_off_afterwards(
    scene: Scene, clip: Attempt
) -> None:
    ended(scene, clip)
    weigh(scene, clip, BEFORE)

    scene.confirm(clip, {"Black E": "3"})

    assert figures(scene) == (132, False, 132)


@pytest.mark.parametrize("when", [AFTER_END, None])
def test_after_it_ended_still_asks_whether_it_was_this_print(
    scene: Scene, clip: Attempt, when: WeighedWhen | None
) -> None:
    ended(scene, clip)

    with pytest.raises(ConflictError) as refused:
        weigh(scene, clip, when)

    assert refused.value.code == "question_changed"
    assert refused.value.context["preview"]["question"] == WeighQuestion.MEASURED_PRINT


def test_another_ended_print_is_still_asked_about(scene: Scene, clip: Attempt) -> None:
    ended(scene, clip)
    earlier = scene.end(scene.start_print("Earlier", 1, started="12:00", seen="13:00"), "13:00")

    with pytest.raises(ConflictError) as refused, scene.session.begin_nested():
        weigh(scene, clip, AFTER_START)

    preview = refused.value.context["preview"]
    assert preview["question"] == WeighQuestion.UNCONFIRMED_PRINTS
    assert [one["attempt_id"] for one in preview["prints"]] == [str(earlier.id)]


def test_another_print_that_started_meanwhile_is_asked_about(scene: Scene, clip: Attempt) -> None:
    confirmed("3")(scene, clip)
    second = scene.start_print("Second clip", 1, started="18:17", seen="18:18")

    with pytest.raises(ConflictError) as refused, scene.session.begin_nested():
        weigh(scene, clip, AFTER_START)

    preview = refused.value.context["preview"]
    assert preview["question"] == WeighQuestion.PRINT_RUNNING
    assert [one["attempt_id"] for one in preview["prints"]] == [str(second.id)]


def test_the_grams_of_a_print_after_it_come_off_too(scene: Scene, clip: Attempt) -> None:
    """The weighing was during Test clip, so before the print that came after that one."""
    confirmed("3")(scene, clip)
    second = scene.end(scene.start_print("Second clip", 1, started="18:17", seen="18:20"), "18:20")
    scene.confirm(second, {"Black E": "10"})

    weigh(scene, clip, AFTER_START)

    assert figures(scene) == (125, True, 122)


def test_the_preview_says_the_same_as_the_save(scene: Scene, clip: Attempt) -> None:
    confirmed("3")(scene, clip)
    answers = {"when": AFTER_START, "seen_attempt_id": clip.id}

    preview = ask(scene, "Black E", 335, **answers)

    assert (preview.question, preview.after) == (None, weigh(scene, clip, AFTER_START).after)
