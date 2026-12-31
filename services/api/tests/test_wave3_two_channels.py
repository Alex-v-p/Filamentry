"""Two colours of one print from one spool, one of them still unknown: a weighing completes it."""

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.printer import completion
from filamentry.spools.contracts import UsageLine
from tests.filament_scene import enclosure_scene
from tests.test_printer_from_weighing import say_yes

pytestmark = pytest.mark.postgres


def test_the_measured_total_replaces_both_lines(session: Session) -> None:
    scene = enclosure_scene(session)
    attempt = scene.end(scene.start_print("Two-tone label", 1, 2))
    white = scene.spools["White"]
    lines = (
        UsageLine(white, 1, Decimal(2), Provenance.MANUAL),
        UsageLine(white, 2, None, Provenance.MANUAL),
    )
    completion.confirm(session, OWNER, attempt, completion.Confirmation(lines=lines), str(uuid4()))
    assert not attempt.settlement_complete

    saved = say_yes(scene, "White", 780, attempt)

    assert saved.used_g == 6
    white_id, black_id = (str(scene.spools[one]) for one in ("White", "Black A"))
    [line] = [one for one in attempt.usage_lines if one["spool_id"] == white_id]
    assert (line["grams"], line["provenance"]) == ("6", "measured")
    # Black A was in slot 1 and the form left it out. That is no answer (D6, "Spool changed during
    # the print": "Empty isn't allowed"), so its line stays open.
    [left_out] = [one for one in attempt.usage_lines if one["spool_id"] == black_id]
    assert left_out["grams"] is None
    assert not attempt.settlement_complete
