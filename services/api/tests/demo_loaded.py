"""For tests about the recorded printer that don't need the sample models. Holds no tests.

The recording is only a printer source while the demo data is loaded (D9, "Behaviour: printer
settings"), and loading all of it takes seconds.
"""

import pytest
from sqlalchemy.orm import Session

from filamentry.core import demo_port
from filamentry.core.demo_port import DemoNow
from filamentry.demo.models import SINGLE_ROW, DemoStateRow
from filamentry.demo.state import DemoStatus


class _LoadedUnlessSaidOtherwise:
    def now(self, session: Session) -> DemoNow:
        row = session.get(DemoStateRow, SINGLE_ROW)

        return DemoNow(is_loaded=row is None or row.state == DemoStatus.LOADED)


def demo_counts_as_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Until the test itself loads or removes the demo data."""
    monkeypatch.setattr(demo_port, "_connected", [_LoadedUnlessSaidOtherwise()])
