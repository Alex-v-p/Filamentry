"""An unnamed print that was out of sight never takes a named end (I425, N4)."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from filamentry.printer import cc2_identity
from filamentry.printer.cc2_identity import PrintIdentity
from filamentry.printer.cc2_status import Snapshot, kept_fields
from tests.test_printer_cc2_fixes_other_prints import BOTH, FINISHED, NAMELESS, said
from tests.test_printer_cc2_fixes_prints import Attempts, Look, attempts, look, running_at
from tests.test_printer_cc2_support import fake_printer

__all__ = ["attempts", "fake_printer", "look"]

pytestmark = pytest.mark.postgres


@pytest.fixture(autouse=True)
def no_name_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cc2_identity, "_NAME_WAIT", timedelta(0))


def _snapshot(status: dict[str, Any]) -> Snapshot:
    return Snapshot(received_at=datetime(2026, 1, 1, tzinfo=UTC), fields=kept_fields(status))


@pytest.mark.parametrize(
    "end_name",
    [BOTH, {"uuid": BOTH["uuid"]}, {"filename": BOTH["filename"]}],
    ids=["id and file", "id only", "file only"],
)
def test_a_named_end_after_a_restart_is_not_that_of_the_unnamed_print(
    look: Look, attempts: Attempts, end_name: dict[str, str]
) -> None:
    look(said(running_at(45), NAMELESS))

    look(said(FINISHED, end_name), after_restart=True)

    assert attempts() == [("ended_unknown", None)]


def test_the_same_after_a_lost_connection() -> None:
    identity = PrintIdentity()
    running = identity.identified(_snapshot(said(running_at(45), NAMELESS)))

    identity.note_gap()
    ended = identity.identified(_snapshot(said(FINISHED, BOTH)))

    # Another number: the app keeps the two apart.
    assert ended.print_number != running.print_number
    assert ended.identity.job is not None
    assert ended.identity.job.external_id == BOTH["uuid"]


def test_a_nameless_end_after_a_restart_still_ends_the_unnamed_print(
    look: Look, attempts: Attempts
) -> None:
    look(said(running_at(45), NAMELESS))

    look(said(FINISHED, NAMELESS), after_restart=True)

    assert attempts() == [("succeeded", None)]


def test_a_print_that_is_named_after_the_gap_keeps_its_end(look: Look, attempts: Attempts) -> None:
    look(said(running_at(45), NAMELESS))
    look(said(running_at(60), BOTH), after_restart=True)

    look(said(FINISHED, BOTH))

    assert attempts() == [("succeeded", BOTH["filename"])]
