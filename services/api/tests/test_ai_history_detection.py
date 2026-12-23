"""A problem the camera detector found is one entry: found from the alert, the print and a model."""

from dataclasses import replace
from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    OWNER,
    ActivityFilter,
    ActivityOutcome,
    ActivityTopic,
    ActorType,
)
from filamentry.alerts import inbox
from filamentry.core.database import unit_of_work
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewRevision
from filamentry.printer.contracts import AttemptContent
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_ai_detection import Camera, camera

pytestmark = pytest.mark.postgres
__all__ = ["camera"]


@pytest.fixture
def sleeve(session_factory: sessionmaker[Session], camera: Camera) -> UUID:
    """The model on the plate."""
    with unit_of_work(session_factory) as session:
        created = library.create_model(session, OWNER, NewModel("Cable sleeve"))
        revision_id = library.add_revision(session, OWNER, NewRevision(created.part_id, "1"))

    content = AttemptContent(revision_id, copies=1, good=None, failed=None)
    camera.printer.attempt = replace(
        camera.printer.attempt, contents=(content,), contents_known=True
    )

    return created.model_id


def test_a_found_problem_is_one_entry_on_the_clock_of_the_recording(
    session_factory: sessionmaker[Session], camera: Camera, sleeve: UUID
) -> None:
    for _ in range(3):
        camera.look("loose_strands")

    attempt_id = camera.printer.attempt.attempt_id

    with session_factory() as session:
        entries, _ = activity.list_events(
            session, ActivityFilter(topics=(ActivityTopic.ALERTS,)), limit=10
        )
        assert [entry.action for entry in entries] == ["detection.finding_raised"]

        (entry,) = entries
        under = (
            "Found by: Sample AI, no real detection, in 2 simulated pictures. "
            "The print result and your filament are unchanged."
        )
        own = ("AI found possible loose strands", under)
        check_entry(
            entry,
            reads="Found possible loose strands on [Sleeve]",
            under=under,
            linked={attempt_id, sleeve},
            own={attempt_id: own, sleeve: own},
        )
        assert (entry.actor_type, entry.outcome) == (ActorType.AI, ActivityOutcome.SEEN)
        assert entry.sample
        # The second look was enough.
        assert (camera.now - entry.occurred_at).total_seconds() == camera.step_s
        (alert,) = [item for item in entry.items if item.kind == "alert"]
        alert_id = alert.id

    with unit_of_work(session_factory) as session:
        inbox.answer(session, OWNER, alert_id, value=inbox.CONFIRMED)

        answered = the_entry(session, "alert.answered")
        assert written_out(answered.sentence).endswith("of [Sleeve]")
        # Both entries call the alert what it is called.
        assert alert.name in {item.name for item in answered.items if item.kind == "alert"}
        assert sleeve in {item.id for item in answered.items}


def test_a_print_without_a_name_is_left_out_of_the_sentence(
    session_factory: sessionmaker[Session], camera: Camera
) -> None:
    camera.printer.attempt = replace(camera.printer.attempt, label=None)

    for _ in range(2):
        camera.look("part_moved")

    with session_factory() as session:
        entry = the_entry(session, "detection.finding_raised")
        assert written_out(entry.sentence) == "Found a possible part off the bed"
        assert camera.printer.attempt.attempt_id in {item.id for item in entry.items}
