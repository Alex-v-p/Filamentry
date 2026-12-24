"""A print logged by hand that the printer reports too, with a weighing before they are merged.

Black A holds 192 g and is weighed at 172 g while Clip prints from slot 1, which is Unknown. The
print took 30 g, of which 10 g after the weighing.
"""

from datetime import timedelta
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
from filamentry.printer import attempts, completion, merging
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.contracts import SlotChange, SlotKind, UsageLine
from tests.filament_scene import Scene, empty_scene, follow

pytestmark = pytest.mark.postgres


def confirm(scene: Scene, attempt: Attempt, after_weigh_in_g: str | None) -> None:
    line = UsageLine(
        scene.spools["Black A"],
        1,
        Decimal(30),
        Provenance.MANUAL,
        after_weigh_in_g=None if after_weigh_in_g is None else Decimal(after_weigh_in_g),
    )
    completion.confirm(
        scene.session, OWNER, attempt, completion.Confirmation(lines=(line,)), str(uuid4())
    )


@pytest.mark.parametrize("logged_first", [True, False])
def test_a_merged_print_still_asks_what_came_after_the_weighing(
    session: Session, monkeypatch: pytest.MonkeyPatch, logged_first: bool
) -> None:
    """The question is about the record that started first; the observed one is what is left."""
    follow(monkeypatch)
    scene = empty_scene(session)
    black_a = scene.add("Black A", 192)
    first = utc_now() - timedelta(hours=1)
    second = first + timedelta(minutes=1)
    logged = attempts.log(
        session,
        OWNER,
        NewAttempt(
            AttemptState.RUNNING,
            name="Clip",
            printer_id=scene.printer.id,
            started_at=first if logged_first else second,
        ),
    )
    observed = scene.start_print("Clip", 1)
    observed.started_at = second if logged_first else first
    scene.tell(observed)
    asked_about = logged if logged_first else observed

    request = WeighRequest(
        gross_g=Decimal(372),
        seen_question=WeighQuestion.PRINT_RUNNING,
        seen_attempt_id=asked_about.id,
        when=WeighedWhen.AFTER_START,
    )
    filament.save_weighing(session, OWNER, black_a, request, str(uuid4()))
    named = SlotChange(scene.printer.id, SlotKind.FEEDER, 1, black_a, utc_now())
    spools.assign_slot(session, OWNER, named)

    merged = merging.merge(session, OWNER, logged.id, observed.id, logged.version).attempt
    assert scene.amounts("Black A") == [(172, 0)]
    assert scene.free("Black A").is_upper_bound

    merged.state = AttemptState.SUCCEEDED
    merged.ended_after = merged.ended_by = utc_now()
    scene.tell(merged)

    with pytest.raises(ConflictError) as asked, session.begin_nested():
        confirm(scene, merged, None)

    assert asked.value.code == "weigh_in_during_print"

    confirm(scene, merged, "10")
    assert not scene.free("Black A").is_upper_bound
    assert scene.amounts("Black A") == [(162, 162)]
