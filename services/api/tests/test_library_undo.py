"""Undo puts back exactly what was there, for every kind of entry that offers it."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter, UndoAvailability
from filamentry.core.errors import ConflictError
from filamentry.library import service as library
from filamentry.library.contracts import (
    Filament,
    FileRole,
    FitNote,
    FitResult,
    FitSave,
    GeometryFacts,
    LibraryQuery,
    MeasuredSize,
    NewModel,
    NewModelFile,
    NewPart,
    NewRevision,
    RelatedAnswer,
    SizeMm,
    SizeUnit,
    SuggestionOrigin,
    TagSuggestion,
    UnitSave,
)
from filamentry.library.models import (
    Alias,
    Collection,
    CollectionMember,
    FitRecord,
    Model,
    ModelFile,
    Part,
    RelatedModels,
    Revision,
    SavedSearch,
    SourceLink,
    Tag,
    TagName,
    TagProposal,
)
from filamentry.library.revisions import local_today
from filamentry.library.saved_filters import SavedFilters
from tests.test_activity_sentences_support import written_out

pytestmark = pytest.mark.postgres

MOVES_ON = {"version", "updated_at", "last_used_at", "last_opened_at"}
TABLES = (
    Alias,
    Collection,
    CollectionMember,
    FitRecord,
    Model,
    ModelFile,
    Part,
    RelatedModels,
    Revision,
    SavedSearch,
    SourceLink,
    Tag,
    TagName,
    TagProposal,
)


def state(session: Session) -> dict[str, list[Any]]:
    """Every row of the library that the owner's changes can touch."""
    session.flush()
    rows = {}

    for table in TABLES:
        columns = [one for one in table.__table__.columns if one.name not in MOVES_ON]
        rows[table.__tablename__] = sorted(map(tuple, session.execute(select(*columns))), key=str)

    return rows


@dataclass
class Shelf:
    """Two models, one with two parts, with something of everything on them."""

    session: Session

    def __post_init__(self) -> None:
        session = self.session
        comb = library.create_model(
            session,
            OWNER,
            NewModel(
                "Comb",
                notes="In the hall.",
                source_url="https://example.invalid/comb",
                tags=("cable", "two halves"),
                aliases=("kabelkam", "rake"),
                collections=("Workshop",),
            ),
        )
        self.comb, self.comb_part = comb.model_id, comb.part_id
        self.comb_a = library.add_revision(session, OWNER, NewRevision(self.comb_part, "a"))
        self.comb_b = library.add_revision(session, OWNER, NewRevision(self.comb_part, "b"))
        library.set_preferred(session, OWNER, self.comb_a, True)

        box = library.create_model(
            session,
            OWNER,
            NewModel("Box", tags=("two plates",), collections=("Workshop", "Garden")),
        )
        self.box = box.model_id
        self.lid = library.add_part(session, OWNER, NewPart(self.box, "Lid"))
        self.base = library.add_part(session, OWNER, NewPart(self.box, "Base"))
        self.lid_1 = library.add_revision(session, OWNER, NewRevision(self.lid, "1"))
        self.base_1 = library.add_revision(session, OWNER, NewRevision(self.base, "1"))
        self.base_2 = library.add_revision(session, OWNER, NewRevision(self.base, "2"))
        library.set_preferred(session, OWNER, self.lid_1, True)

        self.link_only = library.create_model(session, OWNER, NewModel("Guard")).model_id
        self.file = self._attach(self.comb_a, b"a")
        self._attach(self.comb_b, b"b")

        self.proposal = uuid4()
        library.suggest_tag(
            session,
            TagSuggestion(SuggestionOrigin.RULE, self.box, "small", {}, self.proposal),
        )
        # A tag stays in the list, also when undoing takes it off its last model.
        library.create_tag(session, OWNER, "desk")
        library.create_tag(session, OWNER, "small")
        # Words that a model refused or was only offered: "gone" and "tiny" aren't in the list.
        for refused in ("spare", "gone"):
            library.add_tag(session, OWNER, self.comb, refused)
            library.remove_tag(session, OWNER, self.comb, refused)

        [gone] = [one.id for one in library.list_tags(session).tags if one.name == "gone"]
        library.delete_tag(session, OWNER, gone)
        library.suggest_tag(
            session, TagSuggestion(SuggestionOrigin.RULE, self.box, "tiny", {}, uuid4())
        )
        self.collections = {one.name: one.id for one in library.list_collections(session)}
        self.tags = {one.name: one.id for one in library.list_tags(session).tags}
        filters = SavedFilters(
            tag_ids=(self.tags["two halves"],), collection_ids=(self.collections["Workshop"],)
        )
        self.search = library.create_saved_search(session, OWNER, "Halves", filters).id
        self.link = session.scalars(select(SourceLink.id)).one()
        self.names = {
            one.name: one.id for one in library.list_other_names(session, limit=9, offset=0)[0]
        }

    def _attach(self, revision_id: UUID, content: bytes) -> UUID:
        stored = library.store_file(self.session, BytesIO(content))
        file = NewModelFile(self.comb, revision_id, stored.id, "comb.stl", FileRole.MODEL)
        sides = (Decimal(1), Decimal(2), Decimal(3))
        library.record_geometry(
            self.session, stored.id, GeometryFacts(*sides, None, None, 12, component_count=1)
        )

        return library.attach_file(self.session, OWNER, file)


@pytest.fixture
def shelf(session: Session) -> Shelf:
    return Shelf(session)


def _edit(shelf: Shelf) -> None:
    library.update_model(
        shelf.session,
        OWNER,
        shelf.comb,
        version=shelf.session.get_one(Model, shelf.comb).version,
        details=library.ModelDetails("Rake", "A comb", "You", None, None, None, None),
        aliases=("rake", "hark"),
        collections=("Garden",),
    )


def _change_revision(shelf: Shelf) -> None:
    library.update_revision(
        shelf.session,
        OWNER,
        shelf.comb_b,
        version=shelf.session.get_one(Revision, shelf.comb_b).version,
        label="c",
        notes="Longer teeth",
        archived=False,
    )


def _version(shelf: Shelf, revision_id: UUID) -> int:
    return shelf.session.get_one(Revision, revision_id).version


def both(shelf: Shelf) -> list[UUID]:
    return [shelf.comb, shelf.box]


CHANGES: dict[str, Callable[[Shelf], object]] = {
    "several details": _edit,
    "favourite": lambda s: library.set_favourite(s.session, OWNER, s.comb, True),
    "archived": lambda s: library.set_archived(s.session, OWNER, s.comb, True),
    "tag added": lambda s: library.add_tag(s.session, OWNER, s.comb, "desk"),
    "suggested tag typed": lambda s: library.add_tag(s.session, OWNER, s.box, "small"),
    "tag removed": lambda s: library.remove_tag(s.session, OWNER, s.comb, "cable"),
    "tag kept": lambda s: library.set_tag_lock(s.session, OWNER, s.comb, "cable", True),
    "several tags": lambda s: library.bulk_tags(
        s.session, OWNER, both(s), ["desk", "cable"], ["two halves"]
    ),
    "several collections": lambda s: library.bulk_collections(
        s.session, OWNER, both(s), [s.collections["Garden"]], [s.collections["Workshop"]]
    ),
    "several favourites": lambda s: library.bulk_favourites(s.session, OWNER, both(s), True),
    "several archived": lambda s: library.bulk_archive(s.session, OWNER, both(s), True),
    "collection made": lambda s: library.create_collection(s.session, OWNER, "Attic"),
    "collection renamed": lambda s: library.rename_collection(
        s.session, OWNER, s.collections["Workshop"], "Shed", version=1
    ),
    "collections merged": lambda s: library.merge_collections(
        s.session, OWNER, s.collections["Workshop"], s.collections["Garden"]
    ),
    "collection deleted": lambda s: library.delete_collection(
        s.session, OWNER, s.collections["Workshop"]
    ),
    "tag made": lambda s: library.create_tag(s.session, OWNER, "attic"),
    "tag renamed": lambda s: library.rename_tag(
        s.session, OWNER, s.tags["cable"], "snoer", version=1
    ),
    "tags merged": lambda s: library.merge_tags(
        s.session, OWNER, s.tags["two halves"], s.tags["two plates"]
    ),
    "doubles merged": lambda s: library.merge_tags(
        s.session, OWNER, s.tags["two halves"], s.tags["cable"]
    ),
    "tag merged into a refused one": lambda s: library.merge_tags(
        s.session, OWNER, s.tags["cable"], s.tags["spare"]
    ),
    "tag merged into a suggested one": lambda s: library.merge_tags(
        s.session, OWNER, s.tags["two plates"], s.tags["small"]
    ),
    "tag renamed to a refused one": lambda s: library.rename_tag(
        s.session, OWNER, s.tags["cable"], "gone", version=1
    ),
    "tag renamed to a suggested one": lambda s: library.rename_tag(
        s.session, OWNER, s.tags["two plates"], "tiny", version=1
    ),
    "refused tag renamed": lambda s: library.rename_tag(
        s.session, OWNER, s.tags["spare"], "extra", version=1
    ),
    "tag deleted": lambda s: library.delete_tag(s.session, OWNER, s.tags["cable"]),
    "other name added": lambda s: library.add_other_name(s.session, OWNER, s.comb, "hark"),
    "other name renamed": lambda s: library.rename_other_name(
        s.session, OWNER, s.names["rake"], "hark", version=1
    ),
    "other names merged": lambda s: library.merge_other_names(
        s.session, OWNER, s.names["rake"], s.names["kabelkam"]
    ),
    "other name deleted": lambda s: library.delete_other_name(s.session, OWNER, s.names["rake"]),
    "search saved": lambda s: library.create_saved_search(
        s.session, OWNER, "All", SavedFilters(text="comb")
    ),
    "search changed": lambda s: library.update_saved_search(
        s.session, OWNER, s.search, "Both", SavedFilters(text="comb"), version=1
    ),
    "search deleted": lambda s: library.delete_saved_search(s.session, OWNER, s.search),
    "link added": lambda s: library.add_source(
        s.session, OWNER, s.box, "https://example.invalid/box"
    ),
    "link changed": lambda s: library.update_source(
        s.session, OWNER, s.link, "https://example.invalid/rake", "Rake"
    ),
    "link removed": lambda s: library.remove_source(s.session, OWNER, s.link),
    "part changed": lambda s: library.update_part(
        s.session, OWNER, s.lid, name="Cover", quantity=2
    ),
    "part removed": lambda s: library.update_part(s.session, OWNER, s.lid, archived=True),
    "parts merged": lambda s: library.merge_parts(s.session, OWNER, s.lid, s.base),
    "parts reordered": lambda s: library.reorder_parts(s.session, OWNER, s.box, [s.base, s.lid]),
    "revision changed": _change_revision,
    "revision in use": lambda s: library.set_preferred(s.session, OWNER, s.comb_b, True),
    "revision not in use": lambda s: library.set_preferred(s.session, OWNER, s.comb_a, False),
    "fit": lambda s: library.record_fit(
        s.session, OWNER, FitNote(s.comb_b, FitResult.POOR_FIT, "Loose", local_today())
    ),
    "older fit": lambda s: library.record_fit(
        s.session,
        OWNER,
        FitNote(s.comb_b, FitResult.UNTESTED, None, local_today() - timedelta(days=3)),
    ),
    "filaments": lambda s: library.set_part_filaments(
        s.session, OWNER, s.comb_part, [Filament("PLA", "Red")]
    ),
    "did it fit": lambda s: library.save_fit(
        s.session,
        OWNER,
        s.comb_b,
        FitSave(
            FitResult.FIT_CONFIRMED,
            _version(s, s.comb_b),
            note="Clicks",
            measured=MeasuredSize(x=Decimal("1.5")),
            use_now=True,
        ),
    ),
    "unit": lambda s: library.set_unit(
        s.session,
        OWNER,
        s.comb_a,
        UnitSave(_version(s, s.comb_a), SizeUnit.INCH, also_revision_ids=(s.comb_b,)),
    ),
    "size of a model": lambda s: library.set_model_size(
        s.session,
        OWNER,
        s.link_only,
        version=s.session.get_one(Model, s.link_only).version,
        size=MeasuredSize(z=Decimal(4)),
    ),
    "models related": lambda s: library.answer_related(
        s.session, OWNER, s.comb, s.box, RelatedAnswer.LINKED
    ),
    "own tags only": lambda s: library.set_own_tags_only(s.session, OWNER, s.comb, True),
    "link marked": lambda s: library.mark_source(s.session, OWNER, s.link, is_working=False),
    "file renamed": lambda s: library.rename_file(s.session, OWNER, s.file, "rake.stl"),
    "measured size": lambda s: library.set_revision_size(
        s.session, OWNER, s.comb_a, SizeMm(Decimal("10.5"), Decimal(20), Decimal(30))
    ),
}


def undo(session: Session, event_id: UUID) -> UUID:
    """As a caller that found nothing against archiving the models."""
    return library.undo(session, OWNER, event_id, check_archiving=lambda model_ids: None)


def newest(session: Session) -> UUID:
    entries, _ = activity.list_events(session, ActivityFilter(), limit=1)

    return entries[0].id


@pytest.mark.parametrize("name", CHANGES)
def test_undo_and_put_back(shelf: Shelf, name: str) -> None:
    session = shelf.session
    before = state(session)

    CHANGES[name](shelf)

    entry_id = newest(session)
    after = state(session)
    assert after != before

    undone_id = undo(session, entry_id)
    assert state(session) == before

    undo(session, undone_id)
    assert state(session) == after

    # Pressing twice makes one undo; the first entry can be undone again after putting it back.
    with pytest.raises(ConflictError) as second:
        undo(session, undone_id)

    assert second.value.code == "already_undone"
    undo(session, entry_id)
    assert state(session) == before


ADDED: dict[str, Callable[[Shelf], UUID]] = {
    "part": lambda s: library.add_part(s.session, OWNER, NewPart(s.box, "Foot")),
    "second part": lambda s: library.add_part(
        s.session, OWNER, NewPart(s.comb, "Handle", first_part_name="Teeth")
    ),
    "split part": lambda s: library.split_part(s.session, OWNER, s.base, [s.base_2], "Foot"),
}


@pytest.mark.parametrize("name", ADDED)
def test_an_added_part_is_removed_and_not_deleted(shelf: Shelf, name: str) -> None:
    session = shelf.session
    before = state(session)
    part_id = ADDED[name](shelf)
    after = state(session)

    undone_id = library.undo(session, OWNER, newest(session))

    assert session.get_one(Part, part_id).archived_at is not None
    left = {
        table: [row for row in rows if part_id not in row] for table, rows in state(session).items()
    }
    assert left == before

    library.undo(session, OWNER, undone_id)
    assert state(session) == after


def test_an_added_revision_goes_out_of_use(shelf: Shelf) -> None:
    session = shelf.session
    library.set_preferred(session, OWNER, shelf.comb_a, False)
    revision_id = library.add_revision(session, OWNER, NewRevision(shelf.comb_part, "c"))
    in_use = library.parts_of(session, shelf.comb)[0].best_revision
    assert in_use is not None
    assert in_use.revision_id == revision_id

    library.undo(session, OWNER, newest(session))

    in_use = library.parts_of(session, shelf.comb)[0].best_revision
    assert in_use is not None
    assert in_use.revision_id == shelf.comb_b


def test_an_undo_that_came_too_late_is_refused(shelf: Shelf) -> None:
    session = shelf.session
    event_id = library.set_favourite(session, OWNER, shelf.comb, True)
    assert event_id is not None
    # Without an entry in the history, so that only the value itself tells.
    session.get_one(Model, shelf.comb, populate_existing=True).favourited_at = None
    session.flush()

    with pytest.raises(ConflictError) as refusal:
        library.undo(session, OWNER, event_id)

    assert (refusal.value.code, refusal.value.context["reason"]) == (
        "cannot_be_undone",
        "changed_since",
    )


def test_an_undo_that_archives_needs_a_check(shelf: Shelf) -> None:
    session = shelf.session
    library.bulk_archive(session, OWNER, both(shelf), True)
    put_back = library.bulk_archive(session, OWNER, both(shelf), False).event_id
    assert put_back is not None
    asked: list[UUID] = []

    def is_printing(model_ids: Sequence[UUID]) -> None:
        asked.extend(model_ids)
        raise ConflictError("It's printing now.", code="printing")

    with pytest.raises(ConflictError) as unchecked:
        library.undo(session, OWNER, put_back)

    with pytest.raises(ConflictError) as refused:
        library.undo(session, OWNER, put_back, check_archiving=is_printing)

    assert (unchecked.value.code, refused.value.code) == ("archiving_not_checked", "printing")
    assert set(asked) == set(both(shelf))
    assert library.library_counts(session).archived == 0


def test_a_collection_can_be_taken_back_until_a_model_is_in_it(shelf: Shelf) -> None:
    session = shelf.session
    made = library.create_collection(session, OWNER, "Attic")
    filled = library.bulk_collections(session, OWNER, [shelf.comb], [made.id], [])
    assert made.event_id is not None
    assert filled.event_id is not None

    with pytest.raises(ConflictError):
        library.undo(session, OWNER, made.event_id)

    library.undo(session, OWNER, filled.event_id)
    library.undo(session, OWNER, made.event_id)

    assert "Attic" not in {one.name for one in library.list_collections(session)}


def test_a_merge_can_be_undone_while_the_other_collection_exists(shelf: Shelf) -> None:
    session = shelf.session
    garden = shelf.collections["Garden"]
    merged = library.merge_collections(session, OWNER, shelf.collections["Workshop"], garden)
    assert merged.event_id is not None

    renamed = library.rename_collection(session, OWNER, garden, "Outdoor", version=1)
    entry = activity.get_event(session, merged.event_id)
    assert entry.undo.availability is UndoAvailability.POSSIBLE
    assert renamed.models == 2

    library.delete_collection(session, OWNER, garden)

    with pytest.raises(ConflictError) as refusal:
        library.undo(session, OWNER, merged.event_id)

    assert refusal.value.code == "cannot_be_undone"


def test_a_collection_that_a_new_model_joined_cannot_be_taken_back(shelf: Shelf) -> None:
    session = shelf.session
    made = library.create_collection(session, OWNER, "Attic")
    library.create_model(session, OWNER, NewModel("Lamp", collections=("Attic",)))
    assert made.event_id is not None

    entry = activity.get_event(session, made.event_id)

    assert entry.undo.availability is UndoAvailability.IMPOSSIBLE


def test_a_name_that_was_used_again_stands_in_the_way(shelf: Shelf) -> None:
    session = shelf.session
    deleted = library.delete_collection(session, OWNER, shelf.collections["Garden"])
    library.create_collection(session, OWNER, "garden")
    assert deleted.event_id is not None

    with pytest.raises(ConflictError) as refusal:
        library.undo(session, OWNER, deleted.event_id)

    assert refusal.value.code == "cannot_be_undone"


def test_the_words_of_an_undo(shelf: Shelf) -> None:
    session = shelf.session
    event_id = library.add_tag(session, OWNER, shelf.comb, "desk")
    assert event_id is not None

    undone = activity.get_event(session, library.undo(session, OWNER, event_id))
    back = activity.get_event(session, library.undo(session, OWNER, undone.id))

    assert written_out(undone.sentence) == 'Undid the tag "desk" on [Comb]'
    assert written_out(undone.detail).startswith(
        "Tags cable, desk, two halves to cable, two halves. Undoes the entry of "
    )
    assert written_out(back.sentence) == 'Put back the tag "desk" on [Comb]'


def test_the_search_follows_an_undo(shelf: Shelf) -> None:
    session = shelf.session
    merged = library.rename_tag(session, OWNER, shelf.tags["cable"], "snoer", version=1)
    assert merged.event_id is not None
    assert library.ranked_models(session, LibraryQuery(text="snoer")).model_ids == (shelf.comb,)

    library.undo(session, OWNER, merged.event_id)

    assert library.ranked_models(session, LibraryQuery(text="snoer")).model_ids == ()
    assert library.ranked_models(session, LibraryQuery(text="cable")).model_ids == (shelf.comb,)
