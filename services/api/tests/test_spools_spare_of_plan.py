"""The spare of a plate of the accepted plan counts from the next plan (D5), on every spool.

Plate 01 (21.54 g) is planned on Black A with 8 % and 3 g extra, so 27 g. It prints from Black C.
"""

from dataclasses import fields
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.planner import service as planner
from filamentry.planner.contracts import PlannerValues
from filamentry.spools import service as spools
from filamentry.spools.free_filament_types import HeldAs
from tests.test_planner_accept_support import Desk, new_desk

pytestmark = pytest.mark.postgres


@pytest.fixture
def desk(session: Session, monkeypatch: pytest.MonkeyPatch) -> Desk:
    return new_desk(session, monkeypatch)


def set_spare(desk: Desk, percent: int, grams: int) -> None:
    now = planner.get_preferences(desk.session)
    values = {one.name: getattr(now, one.name) for one in fields(PlannerValues)}
    values |= {"extra_percent": Decimal(percent), "extra_g": Decimal(grams)}
    planner.save_preferences(desk.session, OWNER, PlannerValues(**values), version=now.version)


def held_by_estimate(desk: Desk, spool: str) -> list[Decimal | None]:
    spool_id = desk.scene.spools[spool]
    free = spools.free_filament(desk.session, [spool_id])[spool_id]

    return [one.grams for one in free.holds if one.held_as is HeldAs.LINKED_ESTIMATE]


@pytest.mark.parametrize(("percent", "grams"), [(0, 0), (50, 50)])
def test_a_planned_plate_on_another_spool_keeps_the_spare_of_its_plan(
    desk: Desk, percent: int, grams: int
) -> None:
    desk.accept()
    desk.scene.set_clock("2026-01-15 20:00")
    desk.scene.start("01", spool="Black C")
    assert held_by_estimate(desk, "Black C") == [27]

    set_spare(desk, percent, grams)

    assert held_by_estimate(desk, "Black C") == [27]
