"""A print that the printer started again, weighed "before it started" about its second part.

Black A holds 192 g in slot 1. The first part of Clip ran for 20 minutes and used 20 g. During the
second part Black A is weighed at 172 g, and the page only asks about that part. The whole print
takes 30 g, so 10 g came off after the weighing and 162 g is left.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.filament import service as filament
from filamentry.filament.schemas_weighing import WeighQuestion, WeighRequest
from filamentry.printer import attempts, filament_use, merging, undoing
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt
from filamentry.printer.print_acts import Done
from filamentry.spools.administration import WeighedWhen
from tests.filament_scene import Scene, empty_scene, follow
from tests.test_printer_merged_answers import answered, confirm, end_now, observed_since

pytestmark = pytest.mark.postgres


@dataclass(frozen=True)
class TwoParts:
    scene: Scene
    first: Attempt
    second: Attempt

    def weigh(self, when: WeighedWhen, about: Attempt, spool: str = "Black A") -> None:
        request = WeighRequest(
            gross_g=Decimal(372),
            seen_question=WeighQuestion.PRINT_RUNNING,
            seen_attempt_id=about.id,
            when=when,
        )
        spool_id = self.scene.spools[spool]
        filament.save_weighing(self.scene.session, OWNER, spool_id, request, str(uuid4()))

    def merge(self, one: Attempt, other: Attempt) -> Done:
        return merging.merge(self.scene.session, OWNER, one.id, other.id, one.version)

    def look_again(self) -> None:
        """What the worker does every minute."""
        filament_use.report_open_prints(self.scene.session)

    def amount(self) -> tuple[object, bool]:
        """What is on Black A, and whether that is "at most"."""
        free = self.scene.free("Black A")

        return free.net_g, free.is_upper_bound


@pytest.fixture(autouse=True)
def followed(monkeypatch: pytest.MonkeyPatch) -> None:
    follow(monkeypatch)


@pytest.fixture
def two_parts(session: Session) -> Callable[[AttemptState], TwoParts]:
    def make(first_ended_as: AttemptState = AttemptState.ENDED_UNKNOWN) -> TwoParts:
        scene = empty_scene(session)
        scene.add("Black A", 192)
        scene.load(1, "Black A")

        first = observed_since(scene, "Clip", utc_now() - timedelta(minutes=60))
        first.state = first_ended_as
        first.ended_after = first.ended_by = utc_now() - timedelta(minutes=40)
        scene.tell(first)

        second = observed_since(scene, "Clip again", utc_now() - timedelta(minutes=29))
        second.possible_duplicate = True
        session.flush()

        return TwoParts(scene, first, second)

    return make


def asks_and_ends_at_162_g(clip: TwoParts, merged: Attempt) -> None:
    clip.look_again()
    assert clip.amount() == (172, True)

    end_now(clip.scene, merged)
    clip.look_again()

    with pytest.raises(ConflictError) as asked, clip.scene.session.begin_nested():
        confirm(clip.scene, merged)

    assert asked.value.code == "weigh_in_during_print"

    confirm(clip.scene, merged, "10")
    clip.look_again()
    assert clip.amount() == (162, False)


@pytest.mark.parametrize("ended_as", [AttemptState.SUCCEEDED, AttemptState.ENDED_UNKNOWN])
def test_before_the_second_part_is_during_the_whole_print(
    two_parts: Callable[[AttemptState], TwoParts], ended_as: AttemptState
) -> None:
    clip = two_parts(ended_as)
    clip.weigh(WeighedWhen.BEFORE, clip.second)
    assert clip.amount() == (172, False)

    merged = clip.merge(clip.second, clip.first).attempt

    assert merged.id == clip.first.id
    assert clip.amount() == (172, True)
    asks_and_ends_at_162_g(clip, merged)


def test_also_through_a_record_logged_by_hand_during_the_second_part(
    two_parts: Callable[..., TwoParts],
) -> None:
    """The answer is about that record, which is merged into the second part first."""
    clip = two_parts()
    # Started before the second part, so it is the one that the page asks about.
    logged = attempts.log(
        clip.scene.session,
        OWNER,
        NewAttempt(
            AttemptState.RUNNING,
            name="Clip by hand",
            printer_id=clip.scene.printer.id,
            started_at=utc_now() - timedelta(minutes=30),
        ),
    )
    end_now(clip.scene, clip.second)
    clip.weigh(WeighedWhen.BEFORE, logged)

    second = clip.merge(logged, clip.second).attempt
    merged = clip.merge(second, clip.first).attempt

    assert merged.id == clip.first.id
    asks_and_ends_at_162_g(clip, merged)


def test_also_through_a_third_part(two_parts: Callable[..., TwoParts]) -> None:
    clip = two_parts()
    end_now(clip.scene, clip.second)
    third = observed_since(clip.scene, "Clip once more", utc_now())
    third.possible_duplicate = True
    clip.scene.session.flush()
    clip.weigh(WeighedWhen.BEFORE, third)

    second = clip.merge(third, clip.second).attempt
    merged = clip.merge(second, clip.first).attempt

    assert merged.id == clip.first.id
    asks_and_ends_at_162_g(clip, merged)


def test_after_the_second_part_started_asks_the_same(two_parts: Callable[..., TwoParts]) -> None:
    clip = two_parts()
    clip.weigh(WeighedWhen.AFTER_START, clip.second)

    asks_and_ends_at_162_g(clip, clip.merge(clip.second, clip.first).attempt)


def test_not_sure_about_the_second_part_stays_at_most(
    two_parts: Callable[..., TwoParts],
) -> None:
    clip = two_parts()
    clip.weigh(WeighedWhen.NOT_SURE, clip.second)
    assert clip.amount() == (192, True)

    clip.merge(clip.second, clip.first)
    clip.look_again()

    assert clip.amount() == (192, True)


def test_not_sure_about_one_spool_survives_an_answer_about_another(session: Session) -> None:
    """Nobody said what is in slot 1, so both can be the spool of the print."""
    scene = empty_scene(session)
    first = observed_since(scene, "Clip", utc_now() - timedelta(minutes=60))
    scene.add("Black A", 192)
    scene.add("Black B", 192)
    end_now(scene, first)
    second = observed_since(scene, "Clip again", utc_now())
    second.possible_duplicate = True
    session.flush()
    clip = TwoParts(scene, first, second)
    clip.weigh(WeighedWhen.NOT_SURE, second)
    clip.weigh(WeighedWhen.BEFORE, second, "Black B")
    before = clip.amount()

    clip.merge(second, first)
    clip.look_again()

    assert clip.amount() == before == (192, True)


def test_a_record_of_the_first_part_answers_for_the_whole_print(session: Session) -> None:
    """It was logged by hand before the printer started again, and weighed before it started."""
    clip = answered(session, WeighedWhen.BEFORE, survivor_starts_first=True)
    first = clip.merge().attempt
    end_now(clip.scene, first)
    second = observed_since(clip.scene, "Clip again", utc_now())
    second.possible_duplicate = True
    session.flush()

    merged = merging.merge(session, OWNER, second.id, first.id, second.version).attempt
    clip.look_again()
    assert clip.amount() == (172, False)

    end_now(clip.scene, merged)
    confirm(clip.scene, merged)
    assert clip.amount() == (142, False)


def test_undo_of_the_merge_gives_before_back_to_the_second_part(
    session: Session, two_parts: Callable[..., TwoParts]
) -> None:
    clip = two_parts()
    clip.weigh(WeighedWhen.BEFORE, clip.second)
    done = clip.merge(clip.second, clip.first)
    assert done.undo_id is not None

    undoing.undo(session, OWNER, done.undo_id)
    clip.look_again()

    assert clip.amount() == (172, False)


def test_an_answer_from_before_the_first_part_was_seen_still_counts(session: Session) -> None:
    """The record logged by hand started earlier than the printer said, and was weighed then."""
    clip = answered(session, WeighedWhen.AFTER_START, survivor_starts_first=False)
    first = clip.merge().attempt
    end_now(clip.scene, first)
    second = observed_since(clip.scene, "Clip again", utc_now())
    second.possible_duplicate = True
    session.flush()

    merged = merging.merge(session, OWNER, second.id, first.id, second.version).attempt

    asks_and_ends_at_162_g(TwoParts(clip.scene, first, second), merged)
