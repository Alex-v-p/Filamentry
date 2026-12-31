"""I429: weighing a sample spool while the demo print runs frees nothing when the print ends."""

from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.filament import service as filament
from filamentry.filament.schemas_weighing import WeighQuestion, WeighRequest
from filamentry.printer.contracts import PrinterStatus
from filamentry.spools.administration import WeighedWhen
from tests.filament_scene import at, empty_scene, follow

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize(
    "answer", [WeighedWhen.BEFORE, WeighedWhen.AFTER_START, WeighedWhen.NOT_SURE]
)
def test_the_spool_stays_held_when_the_print_ends_unconfirmed(
    session: Session, monkeypatch: pytest.MonkeyPatch, answer: WeighedWhen
) -> None:
    follow(monkeypatch, is_demo=True)
    demo = empty_scene(session, is_demo=True)
    demo.add("Black A", 192)
    demo.load(1, "Black A")
    label = demo.start_print("Two-tone label", 1)
    demo.report_status(PrinterStatus.PRINTING, at("18:16"))
    request = WeighRequest(
        gross_g=392,
        when=answer,
        seen_question=WeighQuestion.PRINT_RUNNING,
        seen_attempt_id=label.id,
    )

    filament.save_weighing(session, OWNER, demo.spools["Black A"], request, str(uuid4()))
    assert demo.free("Black A").new_plates_g == 0

    demo.printer.last_observed_at = demo.printer.clock_at = at("18:36")
    demo.end(label, "18:36")

    assert not label.usage_confirmed
    assert demo.free("Black A").new_plates_g == 0
    assert demo.free("Black A").holds
