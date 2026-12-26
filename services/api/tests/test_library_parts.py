"""Models with several parts, with the NAS enclosure as the example (B14)."""

import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.activity.models import ActivityRecord
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.library import service as library
from filamentry.library.contracts import (
    FitNote,
    FitResult,
    LibraryQuery,
    NewModel,
    NewPart,
    NewRevision,
    PartKind,
    PrintFact,
    PrintOutcome,
)
from filamentry.library.revisions import local_today
from filamentry.library.views import comparison, model_detail

pytestmark = pytest.mark.postgres


class Enclosure:
    def __init__(self, session: Session) -> None:
        self.model_id = library.create_model(session, OWNER, NewModel("NAS enclosure")).model_id
        self.frame = library.add_part(session, OWNER, NewPart(self.model_id, "Frame"))
        self.rail = library.add_part(session, OWNER, NewPart(self.model_id, "Drive rail", 8))
        self.holder = library.add_part(
            session, OWNER, NewPart(self.model_id, "Nut holder", kind=PartKind.OPTIONAL)
        )
        self.clip = library.add_part(
            session, OWNER, NewPart(self.model_id, "Clip test", kind=PartKind.TEST)
        )
        self.frame_r1 = library.add_revision(
            session, OWNER, NewRevision(self.frame, "r1", fit=FitResult.FIT_CONFIRMED)
        )
        self.rail_r1 = library.add_revision(session, OWNER, NewRevision(self.rail, "r1"))


@pytest.fixture
def enclosure(session: Session) -> Enclosure:
    return Enclosure(session)


def confirm(session: Session, revision_id: UUID) -> None:
    library.record_fit(
        session,
        OWNER,
        FitNote(revision_id, FitResult.FIT_CONFIRMED, None, local_today()),
    )


def best_labels(session: Session, model_id: UUID) -> dict[str | None, str | None]:
    return {
        part.name: part.best_revision.revision_label if part.best_revision else None
        for part in library.parts_of(session, model_id)
    }


def test_the_first_part_of_an_empty_simple_model_takes_the_name(
    session: Session, enclosure: Enclosure
) -> None:
    names = [part.name for part in library.parts_of(session, enclosure.model_id)]

    assert names == ["Frame", "Drive rail", "Nut holder", "Clip test"]


def test_a_part_with_history_needs_a_name_before_a_second_part(session: Session) -> None:
    model = library.create_model(session, OWNER, NewModel("Sleeve"))
    library.add_revision(session, OWNER, NewRevision(model.part_id, "a"))

    with pytest.raises(ConflictError) as refused:
        library.add_part(session, OWNER, NewPart(model.model_id, "Cap"))

    assert refused.value.code == "name_first_part"
    assert refused.value.context["suggested_name"] == "Sleeve"

    library.add_part(session, OWNER, NewPart(model.model_id, "Cap", first_part_name="Body"))

    assert best_labels(session, model.model_id) == {"Body": "a", "Cap": None}


def test_a_new_revision_of_one_part_leaves_the_others_alone(
    session: Session, enclosure: Enclosure
) -> None:
    before = best_labels(session, enclosure.model_id)

    library.add_revision(session, OWNER, NewRevision(enclosure.rail, "r2"))

    assert best_labels(session, enclosure.model_id) == {**before, "Drive rail": "r2"}


def test_a_model_is_proven_only_when_every_needed_part_is(
    session: Session, enclosure: Enclosure
) -> None:
    assert not model_detail(session, enclosure.model_id).proven

    confirm(session, enclosure.rail_r1)

    # The optional holder and the test clip have no confirmed revision.
    assert model_detail(session, enclosure.model_id).proven


def test_the_preferred_revision_beats_a_confirmed_one(
    session: Session, enclosure: Enclosure
) -> None:
    confirm(session, enclosure.rail_r1)
    newer = library.add_revision(session, OWNER, NewRevision(enclosure.rail, "r2"))

    assert best_labels(session, enclosure.model_id)["Drive rail"] == "r1"

    library.set_preferred(session, OWNER, newer, True)

    assert best_labels(session, enclosure.model_id)["Drive rail"] == "r2"


def test_copies_are_counted_per_part_revision(session: Session, enclosure: Enclosure) -> None:
    attempt_id = uuid4()
    library.record_prints(
        session,
        attempt_id,
        [PrintFact(attempt_id, enclosure.rail_r1, PrintOutcome.SUCCESS, 2, 1, 1, finished_at=None)],
    )

    parts = {part.name: part for part in model_detail(session, enclosure.model_id).parts}

    assert (parts["Drive rail"].revisions[0].copies.good) == 1
    assert (parts["Drive rail"].revisions[0].copies.failed) == 1
    assert parts["Frame"].revisions[0].copies.good == 0


def test_search_returns_one_hit_per_model_and_matches_part_names(
    session: Session, enclosure: Enclosure
) -> None:
    hits, total = library.search(session, LibraryQuery(text="drive rail"))

    assert total == 1
    assert hits[0].matched["part"] == "Drive rail"
    assert [ref.part_name for ref in hits[0].best_revisions] == ["Frame", "Drive rail"]


def test_merging_and_splitting_keep_every_revision(session: Session, enclosure: Enclosure) -> None:
    library.merge_parts(session, OWNER, enclosure.rail, enclosure.frame)
    library.merge_parts(session, OWNER, enclosure.rail, enclosure.frame)
    merged = model_detail(session, enclosure.model_id).parts[0]

    assert [revision.id for revision in merged.revisions] == [
        enclosure.frame_r1,
        enclosure.rail_r1,
    ]

    library.split_part(session, OWNER, enclosure.frame, [enclosure.rail_r1], "Sled")
    sled = model_detail(session, enclosure.model_id).parts[-1]

    assert (sled.name, [revision.id for revision in sled.revisions]) == (
        "Sled",
        [enclosure.rail_r1],
    )


def wait_until_blocked(session_factory: sessionmaker[Session]) -> None:
    """Returns once another connection of this database is waiting for a lock."""
    waiting = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )

    for _ in range(500):
        with session_factory() as watcher:
            if watcher.scalar(waiting):
                return

        time.sleep(0.01)

    raise AssertionError("Nothing is waiting for a lock.")


def test_a_revision_added_during_a_merge_is_refused_not_stranded(
    session_factory: sessionmaker[Session],
) -> None:
    with unit_of_work(session_factory) as session:
        enclosure = Enclosure(session)

    def add() -> None:
        with unit_of_work(session_factory) as other:
            library.add_revision(other, OWNER, NewRevision(enclosure.rail, "r2"))

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as merging:
            library.merge_parts(merging, OWNER, enclosure.rail, enclosure.frame)
            adding = pool.submit(add)
            wait_until_blocked(session_factory)

        with pytest.raises(ConflictError) as refused:
            adding.result(timeout=10)

    assert refused.value.code == "part_archived"


def test_a_merge_records_new_labels_and_lost_preferences(
    session: Session, enclosure: Enclosure
) -> None:
    library.set_preferred(session, OWNER, enclosure.frame_r1, True)
    library.set_preferred(session, OWNER, enclosure.rail_r1, True)

    library.merge_parts(session, OWNER, enclosure.rail, enclosure.frame)
    changes = session.scalars(
        select(ActivityRecord.changes).where(ActivityRecord.action == "part.merged")
    ).one()

    moved = str(enclosure.rail_r1)
    assert changes["labels"] == {"from": {moved: "r1"}, "to": {moved: "r1 (Drive rail)"}}
    # The frame keeps the revision it had in use.
    rail, frame, frame_r1 = (
        str(one) for one in (enclosure.rail, enclosure.frame, enclosure.frame_r1)
    )
    assert changes["preferred"] == {
        "from": {rail: moved, frame: frame_r1},
        "to": {rail: None, frame: frame_r1},
    }


def test_a_model_keeps_at_least_one_part(session: Session) -> None:
    model = library.create_model(session, OWNER, NewModel("Sleeve"))

    with pytest.raises(ConflictError):
        library.update_part(session, OWNER, model.part_id, archived=True)


def test_a_new_part_revision_keeps_the_other_parts_as_they_were(
    session: Session, enclosure: Enclosure
) -> None:
    attempt_id = uuid4()
    library.record_prints(
        session,
        attempt_id,
        [PrintFact(attempt_id, enclosure.frame_r1, PrintOutcome.SUCCESS, 1, 1, 0, None)],
    )

    def others() -> list[dict[str, object]]:
        parts = model_detail(session, enclosure.model_id).parts

        return [part.model_dump() for part in parts if part.id != enclosure.rail]

    before = others()
    library.add_revision(session, OWNER, NewRevision(enclosure.rail, "r2"))

    assert others() == before


def test_a_second_part_needs_a_free_name_also_beside_archived_parts(
    session: Session, enclosure: Enclosure
) -> None:
    library.update_part(session, OWNER, enclosure.holder, archived=True)

    with pytest.raises(ConflictError) as taken:
        library.add_part(session, OWNER, NewPart(enclosure.model_id, "nut HOLDER"))

    with pytest.raises(InvalidInputError):
        library.add_part(session, OWNER, NewPart(enclosure.model_id, None))

    assert taken.value.code == "name_taken"


def test_naming_the_first_part_keeps_it_beside_the_new_one(session: Session) -> None:
    model = library.create_model(session, OWNER, NewModel("Sleeve"))

    library.add_part(session, OWNER, NewPart(model.model_id, "Cap", first_part_name="Body"))

    assert [part.name for part in library.parts_of(session, model.model_id)] == ["Body", "Cap"]


def test_an_archived_part_can_be_found_and_restored(session: Session, enclosure: Enclosure) -> None:
    library.update_part(session, OWNER, enclosure.rail, archived=True)

    with pytest.raises(ConflictError):
        library.add_revision(session, OWNER, NewRevision(enclosure.rail, "r2"))

    with pytest.raises(ConflictError):
        comparison(session, enclosure.frame_r1, enclosure.rail_r1)

    [archived] = model_detail(session, enclosure.model_id).archived_parts
    library.update_part(session, OWNER, archived.id, archived=False, version=archived.version)

    assert "Drive rail" in best_labels(session, enclosure.model_id)


def label_in_use(session: Session, enclosure: Enclosure) -> str | None:
    return best_labels(session, enclosure.model_id)["Drive rail"]


@pytest.fixture
def older_rail(session: Session, enclosure: Enclosure) -> UUID:
    """Revision r0 of the rail came from an older file, so the app keeps r1 in use."""
    revision_id = library.add_older_revision(session, OWNER, NewRevision(enclosure.rail, "r0"))
    assert label_in_use(session, enclosure) == "r1"

    return revision_id


@pytest.mark.parametrize("attempt_id", [None, uuid4()], ids=["by hand", "with a print"])
def test_a_confirmed_fit_leaves_what_the_app_keeps_in_use(
    session: Session, enclosure: Enclosure, older_rail: UUID, attempt_id: UUID | None
) -> None:
    """D2, criterion 52: only the owner brings another revision into use."""
    note = FitNote(older_rail, FitResult.FIT_CONFIRMED, None, local_today(), attempt_id)
    library.record_fit(session, OWNER, note)

    assert label_in_use(session, enclosure) == "r1"

    library.set_preferred(session, OWNER, older_rail, True)
    assert label_in_use(session, enclosure) == "r0"


@pytest.mark.usefixtures("older_rail")
@pytest.mark.parametrize("attempt_id", [None, uuid4()], ids=["by hand", "with a print"])
@pytest.mark.parametrize("verdict", [FitResult.POOR_FIT, FitResult.FAILED])
def test_a_poor_verdict_leaves_what_the_app_keeps_in_use(
    session: Session, enclosure: Enclosure, verdict: FitResult, attempt_id: UUID | None
) -> None:
    note = FitNote(enclosure.rail_r1, verdict, None, local_today(), attempt_id)
    library.record_fit(session, OWNER, note)

    assert label_in_use(session, enclosure) == "r1"


def test_a_poor_verdict_on_another_revision_brings_no_older_file_into_use(
    session: Session, enclosure: Enclosure
) -> None:
    library.add_revision(session, OWNER, NewRevision(enclosure.rail, "r2"))
    library.add_older_revision(session, OWNER, NewRevision(enclosure.rail, "r0"))
    library.record_fit(
        session, OWNER, FitNote(enclosure.rail_r1, FitResult.POOR_FIT, None, local_today())
    )

    assert label_in_use(session, enclosure) == "r2"


@pytest.mark.usefixtures("older_rail")
def test_a_revision_added_later_comes_into_use_again(
    session: Session, enclosure: Enclosure
) -> None:
    library.add_revision(session, OWNER, NewRevision(enclosure.rail, "r2"))

    assert label_in_use(session, enclosure) == "r2"


@pytest.mark.usefixtures("older_rail")
def test_choosing_what_the_app_keeps_in_use_makes_it_the_owners_choice(
    session: Session, enclosure: Enclosure
) -> None:
    for _ in range(2):
        library.set_preferred(session, OWNER, enclosure.rail_r1, True)

    library.add_revision(session, OWNER, NewRevision(enclosure.rail, "r2"))
    choices = session.scalars(
        select(ActivityRecord.actor_type)
        .where(
            ActivityRecord.action == "revision.preferred",
            ActivityRecord.target_id == enclosure.rail_r1,
        )
        .order_by(ActivityRecord.id)
    )

    assert label_in_use(session, enclosure) == "r1"
    # What the app stores belongs to the entry of the added revision.
    assert list(choices) == ["owner"]


def test_an_older_file_leaves_the_owners_choice_alone(
    session: Session, enclosure: Enclosure
) -> None:
    library.add_revision(session, OWNER, NewRevision(enclosure.rail, "r2"))
    library.set_preferred(session, OWNER, enclosure.rail_r1, True)
    library.add_older_revision(session, OWNER, NewRevision(enclosure.rail, "r0"))
    library.add_revision(session, OWNER, NewRevision(enclosure.rail, "r3"))

    assert label_in_use(session, enclosure) == "r1"
