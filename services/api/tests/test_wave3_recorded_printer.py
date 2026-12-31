"""The row of the recorded printer can be made before the worker ran, and touches no other."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.settings import get_settings
from filamentry.printer import service as printer
from filamentry.printer.models import Printer
from tests.filament_scene import empty_scene, follow

pytestmark = pytest.mark.postgres


def test_it_makes_the_row_once_and_keeps_watching_the_others(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    own = empty_scene(session).printer
    follow(monkeypatch, is_demo=True)

    first = printer.ensure_recorded_printer(session)
    second = printer.ensure_recorded_printer(session)

    assert first == second
    rows = session.scalars(select(Printer).execution_options(populate_existing=True)).all()
    assert {row.id for row in rows} == {own.id, first}
    assert all(row.configured for row in rows)


def test_without_a_recording_there_is_no_row(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FILAMENTRY_REPLAY_URL", raising=False)
    get_settings.cache_clear()

    assert printer.ensure_recorded_printer(session) is None
    assert session.scalars(select(Printer)).all() == []
