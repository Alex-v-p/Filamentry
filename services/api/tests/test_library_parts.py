"""Models with several parts, with the NAS enclosure as the example (B14)."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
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
from filamentry.library.views import model_detail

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


def test_a_model_keeps_at_least_one_part(session: Session) -> None:
    model = library.create_model(session, OWNER, NewModel("Sleeve"))

    with pytest.raises(ConflictError):
        library.update_part(session, OWNER, model.part_id, archived=True)
