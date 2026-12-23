"""What the history says about files that are read, answered about or left out."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    OWNER,
    ActivityEntry,
    ActivityFilter,
    ActivityOutcome,
    ActorType,
    UndoAvailability,
)
from filamentry.core.database import unit_of_work
from filamentry.imports import decisions, history_text, intake, service
from filamentry.imports.contracts import ImportTarget, NewPlate
from filamentry.imports.history_text import Words
from filamentry.imports.parsing.types import ParseRefused
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from filamentry.library.views import model_detail
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_imports_support import (
    Importer,
    fake_reader,
    importer,
    into_model,
    library_notes,
    plate,
    project,
)

__all__ = ["fake_reader", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


def entries(session: Session, *actions: str) -> list[ActivityEntry]:
    found, _ = activity.list_events(session, ActivityFilter(actions=actions), limit=100)

    return found


def rename_model(session: Session, model_id: UUID, name: str) -> None:
    now = model_detail(session, model_id)
    library.update_model(
        session,
        OWNER,
        model_id,
        version=now.version,
        details=library.ModelDetails(
            name=name,
            description=now.description,
            creator=now.creator,
            origin=now.origin,
            licence=now.licence,
            attribution=now.attribution,
            notes=now.notes,
        ),
        aliases=now.aliases,
        collections=now.collections,
    )


def test_an_uploaded_file_is_added_by_the_owner_and_read_by_the_app(
    importer: Importer, session_factory: Factory
) -> None:
    record = importer.one("comb.3mf", b"comb", project(plate("1", grams="15"), plate("2")))

    with session_factory() as session:
        added = the_entry(session, "model.added")
        read = the_entry(session, "import.read")

    assert (added.actor_type, read.actor_type) == (ActorType.OWNER, ActorType.APP)
    assert written_out(added.detail) == "From **comb.3mf**. 1 part, no estimate yet."

    found = "2 plates, 1 without estimate."
    check_entry(
        read,
        reads="Read **comb.3mf**",
        under=found,
        linked={record.model_id, record.model_file_id, record.id},
        own={record.model_id: ("Filamentry read **comb.3mf**", found)},
    )
    assert read.undo.reason == "not_offered"


def test_an_entry_stays_as_it_was_after_a_rename_and_after_new_words_in_the_code(
    importer: Importer, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = importer.one("comb.3mf", b"comb", project(plate("1", grams="5", seconds=60)))

    with unit_of_work(session_factory) as session:
        (requirement,) = service.plates_for_model(session, record.model_id)
        service.set_manual_estimate(
            session,
            OWNER,
            requirement.plate_id,
            channels=(),
            total_grams=requirement.total_grams,
            duration_s=5400,
        )

    with session_factory() as session:
        before = [the_entry(session, "estimate.set"), the_entry(session, "import.read")]

    monkeypatch.setattr(
        history_text, "estimate_entered", lambda *_: Words(sentence="Other words", detail="Other")
    )
    monkeypatch.setattr(
        history_text, "file_read", lambda *_: Words(sentence="Other words", detail="Other")
    )

    with unit_of_work(session_factory) as session:
        rename_model(session, record.model_id, "Cable comb")

    with session_factory() as session:
        after = [the_entry(session, "estimate.set"), the_entry(session, "import.read")]

    check_entry(
        after[0],
        reads="Entered an estimate for [Plate 1] of [comb]",
        under="5.00 g PETG, 1 min to 5.00 g, 1 h 30 min.",
        own={
            record.model_id: (
                "You entered an estimate for [Plate 1]",
                "5.00 g PETG, 1 min to 5.00 g, 1 h 30 min.",
            )
        },
    )
    assert [(e.sentence, e.detail, e.summary, e.items) for e in after] == [
        (e.sentence, e.detail, e.summary, e.items) for e in before
    ]


def test_a_failed_read_and_the_next_try_are_one_entry_each(
    importer: Importer, session_factory: Factory
) -> None:
    refusal = ParseRefused("damaged_file", "The file is damaged: a part of it cannot be unpacked.")
    record = importer.one("comb.3mf", b"comb", refusal)

    with session_factory() as session:
        failed = the_entry(session, "import.failed")

    check_entry(
        failed,
        reads="Couldn't read **comb.3mf**",
        under=refusal.message,
        linked={record.model_id},
        own={record.model_id: ("Filamentry couldn't read **comb.3mf**", refusal.message)},
    )
    assert failed.outcome is ActivityOutcome.FAILED

    importer.reader.results[b"comb"] = project(plate("1", grams="5"))

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            intake.retry(session, OWNER, decisions.load_record(session, record.id))
            # What comes of it is not known yet.
            assert entries(session, "import.retried") == []

    importer.run()

    with session_factory() as session:
        again = the_entry(session, "import.retried")
        assert entries(session, "import.read") == []
        assert len(entries(session, "import.failed")) == 1

    assert written_out(again.sentence) == "Read **comb.3mf** again"
    assert written_out(again.detail) == "1 plate, 5.00 g estimated."
    assert (again.actor_type, again.outcome) == (ActorType.OWNER, ActivityOutcome.SUCCEEDED)


def test_a_next_try_that_fails_too_says_why(importer: Importer, session_factory: Factory) -> None:
    record = importer.one("comb.3mf", b"comb", ParseRefused("empty_file", "The file is empty."))

    with unit_of_work(session_factory) as session:
        intake.retry(session, OWNER, decisions.load_record(session, record.id))

    importer.run()

    with session_factory() as session:
        again = the_entry(session, "import.retried")
        assert len(entries(session, "import.failed")) == 1

    assert written_out(again.detail) == "The file is empty."
    assert again.outcome is ActivityOutcome.FAILED


def test_an_answer_says_what_it_changed_and_only_once(
    importer: Importer, session_factory: Factory
) -> None:
    first = importer.one("a.3mf", b"a", project(plate("1", grams="10", seconds=3600)))
    second = importer.one("b.3mf", b"b", project(plate("1", grams="12.5", seconds=3600)))

    with session_factory() as session:
        waiting = entries(session, "import.read")[0]

    # Read, but in no model yet.
    assert written_out(waiting.sentence) == "Read **b.3mf**"
    assert {item.kind for item in waiting.items} == {"import"}

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            decisions.choose_owner_of_file(
                session, OWNER, second.id, second.version, project_id=first.project_id
            )

    with session_factory() as session:
        attached = the_entry(session, "estimate.attached")

    change = "10.00 g PETG, 1 h to 12.50 g PETG, 1 h."
    check_entry(
        attached,
        reads="Attached **b.3mf** to [Plate 1] of [a]",
        under=change,
        own={first.model_id: ("You attached **b.3mf** to [Plate 1]", change)},
    )
    assert attached.undo.availability is UndoAvailability.POSSIBLE


def kept_copy(importer: Importer, target: ImportTarget) -> Any:
    [record_id] = importer.add({"copy.3mf": (b"comb", None)}, target, keep_duplicates=True)

    return importer.record(record_id)


def test_a_known_file_that_is_kept_names_both_models(
    importer: Importer, session_factory: Factory
) -> None:
    known = importer.one("comb.3mf", b"comb", project(plate("1")))
    copy = kept_copy(importer, ImportTarget())

    with session_factory() as session:
        apart = the_entry(session, "file.duplicate_linked")

    same = "They have the same file."
    check_entry(
        apart,
        reads="Kept [comb] and [copy] apart",
        under=same,
        own={
            known.model_id: ("You kept it and [copy] apart", same),
            copy.model_id: ("You kept it and [comb] apart", same),
        },
    )


def test_a_known_file_added_to_another_model_is_linked_to_both(
    importer: Importer, session_factory: Factory
) -> None:
    known = importer.one("comb.3mf", b"comb", project(plate("1")))

    with unit_of_work(session_factory) as session:
        tray_id = library.create_model(session, OWNER, NewModel("Tray")).model_id

    kept_copy(importer, into_model(tray_id))
    # In its own model it is only one more file, which the library already says.
    kept_copy(importer, into_model(known.model_id))

    with session_factory() as session:
        linked = the_entry(session, "file.duplicate_linked")

    assert written_out(linked.sentence) == "Linked **copy.3mf** to [comb] and [Tray]"


def test_a_copy_that_is_left_out_is_written_down_once(
    importer: Importer, session_factory: Factory
) -> None:
    importer.one("comb.3mf", b"comb", project(plate("1")))
    copy = importer.one("copy.3mf", b"comb", None)

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            intake.cancel_duplicate(session, OWNER, decisions.load_record(session, copy.id))

    with session_factory() as session:
        check_entry(
            the_entry(session, "import.cancelled"),
            reads="Left out **copy.3mf**",
            under="Nothing was added.",
            linked={copy.id},
        )


def test_demo_data_is_marked_and_what_the_owner_does_with_it_is_not(session: Session) -> None:
    moment = datetime(2026, 1, 13, 17, 5, tzinfo=UTC)

    with service.recorded_as_demo(moment):
        model_id = library.create_model(session, OWNER, NewModel("Comb")).model_id
        plate_id = service.create_plate(session, OWNER, NewPlate(model_id, "Plate 1", ()))

    service.set_manual_estimate(
        session, OWNER, plate_id, channels=(), total_grams=None, duration_s=600
    )
    added = the_entry(session, "plate.added")
    entered = the_entry(session, "estimate.set")

    assert (added.sample, added.occurred_at, added.undo.reason) == (True, moment, "sample_entry")
    assert the_entry(session, "model.added").sample
    assert not entered.sample
    assert entered.undo.availability is UndoAvailability.POSSIBLE
