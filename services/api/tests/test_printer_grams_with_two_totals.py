"""A print of a plate whose file gives two totals that disagree (D3, "States": no grams count).

Nobody knows which one is right, so the print holds the whole spool and its grams are left empty.
"""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from filamentry.imports.parsing.types import (
    ConflictingValue,
    ConflictKind,
    ConflictOrigin,
    ParsedConflict,
    ParsedFile,
)
from tests.test_imports_figures_story import Story, on, story, three_mf
from tests.test_imports_support import fake_reader, importer, library_notes
from tests.test_printer_results_support import Workshop, workshop

__all__ = ["fake_reader", "importer", "library_notes", "story", "workshop"]

pytestmark = pytest.mark.postgres


def two_totals() -> ParsedFile:
    parsed = three_mf(saved=on(10), grams="21.54")
    [plate] = parsed.plates
    values = (
        ConflictingValue(amount=Decimal(25), origin=ConflictOrigin.SLICE_RESULTS),
        ConflictingValue(amount=Decimal("21.54"), origin=ConflictOrigin.FILAMENT_SUM),
    )
    conflict = ParsedConflict(kind=ConflictKind.PLATE_TOTAL, values=values)

    return parsed.model_copy(
        update={"plates": (plate.model_copy(update={"conflicts": (conflict,)}),)}
    )


def test_two_totals_hold_the_whole_spool_until_one_is_chosen(
    workshop: Workshop, story: Story, client: TestClient
) -> None:
    story.file("clip.3mf", two_totals())
    plate_id = story.plate.plate_id
    clip = workshop.observed("Clip", started="19:45", ended="21:54", plate_id=plate_id)

    assert workshop.is_held_whole("Black A")
    assert workshop.new_plates("Black A") == [0]
    [line] = workshop.form(clip)["lines"]
    assert line["suggested_g"] is None
    assert workshop.to_confirm()[str(clip)] is not None

    # A print that starts after the owner chose holds only what it needs.
    workshop.confirm(clip, lines=[workshop.line("Black A", "20")])
    [shown] = client.get(f"/api/v1/imports/plates/{plate_id}/figures").json()
    url = f"/api/v1/imports/figures/{shown['summary']['estimate_id']}/choose-value"
    chosen = client.post(url, json={"kind": "plate_total", "origin": "filament_sum"})
    assert chosen.status_code == 200, chosen.text
    workshop.observed("Clip again", started="22:00", plate_id=plate_id)

    assert not workshop.is_held_whole("Black A")
