"""What the history says about the model of a print, its plate, its note and its alerts."""

from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    ActivityEntry,
    ActivityFilter,
    ActorType,
    UndoAvailability,
)
from filamentry.printer.contracts import PrinterStatus
from filamentry.printer.observer import Observation
from tests.test_activity_sentences_support import written_out
from tests.test_printer_fixes_support import black_b, confirm, line, log_print, plates
from tests.test_printer_history_support import (
    Comb,
    Enclosure,
    change,
    comb,
    enclosure,
    last_of,
    own_texts,
    reads,
)
from tests.test_printer_support import (
    Bench,
    Others,
    bench,
    look,
    others,
    picture,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = [
    "bench",
    "black_b",
    "comb",
    "enclosure",
    "others",
    "plates",
    "printer_settings",
    "replay_requests",
]

type Factory = sessionmaker[Session]


def test_taking_back_without_a_model_opens_the_question_again(
    client: TestClient, session_factory: Factory, plates: Others
) -> None:
    attempt = log_print(client, name="Clip")
    outside = change(client, attempt, "match", not_in_library=True)
    change(client, outside, "match/undo")
    entry = last_of(session_factory, attempt)

    assert reads(entry)[0] == "Opened the question about the model of the print [Clip] again"
    assert list(own_texts(entry).values()) == [
        ("You opened the question about its model again", "")
    ]
    assert entry.undo.availability is UndoAvailability.POSSIBLE


def test_a_partly_known_plate_says_that_there_was_more(
    client: TestClient, session_factory: Factory, plates: Others, enclosure: Enclosure
) -> None:
    # An object that nobody linked yet can be another copy of any part.
    plates.plates[enclosure.plate] = replace(
        plates.plates[enclosure.plate], unassigned_objects=("clip",)
    )
    attempt = log_print(client, plate_id=str(enclosure.plate))
    contents = [{"revision_id": str(enclosure.rail), "copies": 3}]
    changed = change(client, attempt, "contents", contents=contents)
    partly = last_of(session_factory, attempt)
    change(client, changed, "contents", contents=contents, is_everything=True)
    everything = last_of(session_factory, attempt)

    assert reads(partly)[1].endswith(" to 3 [Rail] and other parts, unknown which.")
    assert reads(everything)[1] == "3 [Rail] and other parts, unknown which to 3 [Rail]."


def test_a_correction_of_only_the_note_is_about_the_note(
    client: TestClient, session_factory: Factory, comb: Comb, black_b: UUID
) -> None:
    form: dict[str, Any] = {"outcome": "succeeded", "lines": [line(black_b, "22")]}
    attempt = log_print(client, plate_id=str(comb.plate))
    saved = confirm(client, attempt, **form).json()
    noted = confirm(client, saved, **form, corrects=1, notes="Slow").json()
    added = last_of(session_factory, attempt)
    confirm(client, noted, **form, corrects=1, notes=" ")
    removed = last_of(session_factory, attempt)

    assert reads(added)[0] == "Added a note to the print of [Cable comb]"
    assert reads(removed)[0] == "Removed the note of the print of [Cable comb]"
    assert removed.undo.availability is UndoAvailability.POSSIBLE


# --- Alerts -------------------------------------------------------------------------------------


def _opened(factory: Factory) -> list[ActivityEntry]:
    """Oldest first."""
    with factory() as session:
        entries, _ = activity.list_events(
            session, ActivityFilter(actions=("alert.opened",)), limit=50
        )

    return entries[::-1]


def test_a_problem_in_the_recording_is_named_with_its_print(
    session_factory: Factory, others: Others, replay_requests: list[httpx.Request]
) -> None:
    loop = Observation()

    for _ in range(8):
        loop.run(session_factory)

    found = [
        entry for entry in _opened(session_factory) if entry.facts["category"] == "visual_failure"
    ]

    assert [written_out(entry.sentence).partition(" on [")[0] for entry in found] == [
        "Found a possible lifted corner",
        "Found possible loose strands",
    ]
    assert all(" on [" in written_out(entry.sentence) for entry in found)
    assert {entry.actor_type for entry in found} == {ActorType.CONNECTOR}


@pytest.mark.parametrize(
    ("status", "ending"),
    [(PrinterStatus.PRINTING, " The printer itself still answered."), (None, "")],
)
def test_a_lost_camera_says_whether_the_printer_still_answered(
    bench: Bench, others: Others, status: PrinterStatus | None, ending: str
) -> None:
    bench.see(look(0), picture(0, "first"))

    for seconds in range(10, 80, 10):
        bench.see(look(seconds, status))

    [lost] = _opened(bench.factory)

    assert written_out(lost.sentence) == "Camera picture lost"
    assert written_out(lost.detail).startswith("No new picture since ")
    assert written_out(lost.detail).partition(".")[2] == ending


def test_an_alert_cannot_be_closed_as_an_action_of_its_own(client: TestClient) -> None:
    closing = client.post(
        f"/api/v1/alerts/{uuid4()}/resolve", headers={"Idempotency-Key": str(uuid4())}
    )

    assert (closing.status_code, closing.json()["code"]) == (404, "unknown_route")
