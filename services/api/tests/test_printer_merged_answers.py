"""What the owner answered at a weighing still counts after the print was merged (I449).

Black A holds 192 g and is weighed at 172 g while Clip prints from slot 1, which is Unknown. The
question is about the record logged by hand. The observed record stays after the merge.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.core.signals import Provenance
from filamentry.filament import service as filament
from filamentry.filament.schemas_weighing import WeighQuestion, WeighRequest
from filamentry.printer import attempts, completion, filament_use, merging, undoing
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt, Job
from filamentry.printer.print_acts import Done
from filamentry.spools import service as spools
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.contracts import SlotChange, SlotKind, UsageLine
from tests.filament_scene import Scene, empty_scene, follow

pytestmark = pytest.mark.postgres


@dataclass(frozen=True)
class Answered:
    scene: Scene
    logged: Attempt
    observed: Attempt

    def merge(self) -> Done:
        return merging.merge(
            self.scene.session, OWNER, self.logged.id, self.observed.id, self.logged.version
        )

    def look_again(self) -> None:
        """What the worker does every minute."""
        filament_use.report_open_prints(self.scene.session)

    def amount(self) -> tuple[object, bool]:
        """What is on Black A, and whether that is "at most"."""
        free = self.scene.free("Black A")

        return free.net_g, free.is_upper_bound


def answered(session: Session, when: WeighedWhen, *, survivor_starts_first: bool) -> Answered:
    scene = empty_scene(session)
    black_a = scene.add("Black A", 192)
    logged_from = utc_now() - timedelta(hours=1)
    logged = attempts.log(
        session,
        OWNER,
        NewAttempt(
            AttemptState.RUNNING, name="Clip", printer_id=scene.printer.id, started_at=logged_from
        ),
    )
    request = WeighRequest(
        gross_g=Decimal(372),
        seen_question=WeighQuestion.PRINT_RUNNING,
        seen_attempt_id=logged.id,
        when=when,
    )
    filament.save_weighing(session, OWNER, black_a, request, str(uuid4()))

    observed_from = logged_from - timedelta(minutes=3) if survivor_starts_first else utc_now()
    observed = observed_since(scene, "Clip", observed_from)
    named = SlotChange(scene.printer.id, SlotKind.FEEDER, 1, black_a, utc_now())
    spools.assign_slot(session, OWNER, named)

    return Answered(scene, logged, observed)


def observed_since(scene: Scene, label: str, started_at: datetime) -> Attempt:
    attempt = scene.start_print(label, 1)
    job = scene.session.get_one(Job, attempt.observed_job_id)
    job.first_seen_at = attempt.started_at = started_at
    job.last_seen_at = utc_now()
    scene.tell(attempt)

    return attempt


def end_now(scene: Scene, attempt: Attempt) -> None:
    attempt.state = AttemptState.SUCCEEDED
    attempt.ended_after = attempt.ended_by = utc_now()
    scene.tell(attempt)


def confirm(scene: Scene, attempt: Attempt, after_weigh_in_g: str | None = None) -> None:
    """The print took 30 g."""
    line = UsageLine(
        scene.spools["Black A"],
        1,
        Decimal(30),
        Provenance.MANUAL,
        after_weigh_in_g=None if after_weigh_in_g is None else Decimal(after_weigh_in_g),
    )
    form = completion.Confirmation(lines=(line,))
    completion.confirm(scene.session, OWNER, attempt, form, str(uuid4()))


@pytest.fixture(autouse=True)
def followed(monkeypatch: pytest.MonkeyPatch) -> None:
    follow(monkeypatch)


in_both_orders = pytest.mark.parametrize("survivor_starts_first", [True, False])


@in_both_orders
def test_after_it_started_asks_what_came_off_after_the_weighing(
    session: Session, survivor_starts_first: bool
) -> None:
    clip = answered(session, WeighedWhen.AFTER_START, survivor_starts_first=survivor_starts_first)

    merged = clip.merge().attempt
    clip.look_again()

    assert merged.id == clip.observed.id
    assert clip.amount() == (172, True)
    assert clip.scene.free("Black A").new_plates_g == 0

    end_now(clip.scene, merged)

    with pytest.raises(ConflictError) as asked, session.begin_nested():
        confirm(clip.scene, merged)

    assert asked.value.code == "weigh_in_during_print"

    # 10 g of the 30 g came off after the weighing. Without the answer all of it would: 142 g.
    confirm(clip.scene, merged, "10")
    assert clip.amount() == (162, False)


@in_both_orders
def test_before_it_started_asks_nothing_more(session: Session, survivor_starts_first: bool) -> None:
    clip = answered(session, WeighedWhen.BEFORE, survivor_starts_first=survivor_starts_first)

    merged = clip.merge().attempt
    clip.look_again()

    assert clip.amount() == (172, False)

    end_now(clip.scene, merged)
    confirm(clip.scene, merged)
    assert clip.amount() == (142, False)


@in_both_orders
def test_not_sure_stays_at_most(session: Session, survivor_starts_first: bool) -> None:
    """The weighing doesn't count, and nobody knows what the print took before it."""
    clip = answered(session, WeighedWhen.NOT_SURE, survivor_starts_first=survivor_starts_first)
    before = clip.amount()
    assert before == (192, True)

    clip.merge()
    clip.look_again()

    assert clip.amount() == before


@in_both_orders
@pytest.mark.parametrize(
    "when", [WeighedWhen.BEFORE, WeighedWhen.AFTER_START, WeighedWhen.NOT_SURE]
)
def test_undo_of_the_merge_gives_the_answer_back_to_its_own_record(
    session: Session, when: WeighedWhen, survivor_starts_first: bool
) -> None:
    clip = answered(session, when, survivor_starts_first=survivor_starts_first)
    clip.look_again()
    before = clip.scene.free("Black A")
    done = clip.merge()
    assert done.undo_id is not None

    undoing.undo(session, OWNER, done.undo_id)
    assert clip.scene.free("Black A") == before

    clip.look_again()
    assert clip.scene.free("Black A") == before


def test_a_record_merged_through_another_one_keeps_its_answer(session: Session) -> None:
    """Logged by hand, merged into the second observed print, and that one into the first."""
    clip = answered(session, WeighedWhen.NOT_SURE, survivor_starts_first=False)
    second = clip.merge().attempt
    # A printer has one print at a time.
    end_now(clip.scene, second)
    first = observed_since(clip.scene, "Clip before", utc_now() - timedelta(minutes=30))
    end_now(clip.scene, first)
    second.possible_duplicate = True
    session.flush()

    last = merging.merge(session, OWNER, second.id, first.id, second.version).attempt
    clip.look_again()

    assert last.id == first.id
    assert clip.amount() == (192, True)
