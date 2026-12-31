"""Filament comes off once: two records of what may be one print (D6, "Merging two records")."""

from decimal import Decimal

import pytest

from filamentry.printer.contracts import AttemptState
from tests.test_printer_results_support import Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]


def test_criterion_54_a_second_record_of_a_counted_print_books_nothing(workshop: Workshop) -> None:
    """I405: both were booked, 43.08 g for one plate."""
    workshop.model("Tests", "Clip", "Sleeve")
    plate = workshop.plate("Tests", "01", "21.54", "Clip", "Sleeve")
    parts = [
        {"revision_id": str(workshop.revisions[part]), "good": 1, "failed": 0}
        for part in ("Clip", "Sleeve")
    ]
    lines = [workshop.line("Black A", "21.54")]
    observed = workshop.observed(
        "Plate 01", started="19:45", ended="21:54", plate_id=plate, run="Plate 01"
    )
    workshop.confirm(observed, contents=parts, lines=lines)
    assert workshop.net("Black A") == Decimal("161.46")

    logged = workshop.log(
        plate_id=str(plate), started_at="19:45", ended_at="21:50", contents=parts, lines=lines
    )

    # The question is open: nothing more comes off, and the pieces count once.
    assert workshop.net("Black A") == Decimal("161.46")
    assert workshop.good_pieces("Tests") == 2
    assert (logged["waiting_because"], logged["usage_confirmed"]) == ("same_print", False)
    assert logged["merge_candidates"] == [str(observed)]
    assert workshop.to_confirm() == {logged["id"]: "same_print"}

    # "They're two prints".
    answered = workshop.send(logged["id"], "not-the-same", other_attempt_id=str(observed)).json()

    assert workshop.net("Black A") == Decimal("139.92")
    assert workshop.good_pieces("Tests") == 4
    assert (answered["waiting_because"], answered["merge_candidates"]) == (None, [])
    assert workshop.to_confirm() == {}
    assert AttemptState(answered["state"]) is AttemptState.SUCCEEDED
