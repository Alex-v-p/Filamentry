"""Editing, merging and splitting parts, their colours and the picture of a model (D10)."""

from datetime import timedelta
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.activity.models import ActivityRecord
from filamentry.catalogue import removal
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, DomainError, InvalidInputError
from filamentry.library import part_colours
from filamentry.library import service as library
from filamentry.library.contracts import (
    Filament,
    FileRole,
    FitNote,
    FitResult,
    NewModel,
    NewModelFile,
    NewPart,
    NewRevision,
    PartKind,
    PrintFact,
    PrintOutcome,
)
from filamentry.library.in_use import standings_of
from filamentry.library.models import ModelFile, Part, Revision
from filamentry.library.revisions import local_today
from filamentry.library.service import PartEdit, PartOfPlate

pytestmark = pytest.mark.postgres

BLACK = Filament("PETG", "Black")
WHITE = Filament("PETG", "White")


class Rails:
    """Two parts with the same shape and one with another."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.model_id = library.create_model(session, OWNER, NewModel("NAS enclosure")).model_id
        self.left = library.add_part(session, OWNER, NewPart(self.model_id, "Rail L", 3))
        self.right = library.add_part(session, OWNER, NewPart(self.model_id, "Rail R", 5))
        self.frame = library.add_part(session, OWNER, NewPart(self.model_id, "Frame"))
        self.revisions = {
            part_id: library.add_revision(session, OWNER, NewRevision(part_id, "1"))
            for part_id in (self.left, self.right, self.frame)
        }

    @property
    def shapes(self) -> dict[UUID, tuple[str, ...]]:
        names = {self.left: "rail", self.right: "rail", self.frame: "frame"}

        return {revision: (names[part_id],) for part_id, revision in self.revisions.items()}

    @property
    def now(self) -> dict[str | None, tuple[int, str]]:
        return {
            part.name: (part.quantity, part.kind.value)
            for part in library.parts_of(self.session, self.model_id)
        }

    def edits(self, **changed: dict[str, object]) -> list[PartEdit]:
        """Every part as it is, with these changes by its name with an underscore."""
        found = []

        for info in library.parts_of(self.session, self.model_id):
            version = self.session.get_one(Part, info.part_id).version
            values: dict[str, object] = {
                "part_id": info.part_id,
                "version": version,
                "name": info.name,
                "quantity": info.quantity,
                "kind": info.kind,
                **changed.get((info.name or "").replace(" ", "_"), {}),
            }
            found.append(PartEdit(**values))  # type: ignore[arg-type]

        return found

    def save(self, edits: list[PartEdit]) -> UUID | None:
        return library.save_parts(
            self.session, OWNER, self.model_id, edits, shapes=self.shapes
        ).event_id

    def undo(self, event_id: UUID | None) -> None:
        assert event_id is not None
        removal.undo(self.session, OWNER, event_id)


@pytest.fixture
def rails(session: Session) -> Rails:
    return Rails(session)


# --- Merging --------------------------------------------------------------------------------------


def test_merging_adds_the_numbers_and_an_undo_takes_them_apart(rails: Rails) -> None:
    before = rails.now
    event_id = library.merge_parts(
        rails.session, OWNER, rails.right, rails.left, shapes=rails.shapes
    )

    assert rails.now == {"Rail L": (8, "needed"), "Frame": (1, "needed")}
    left, right = (
        rails.session.get_one(Revision, rails.revisions[one]) for one in (rails.left, rails.right)
    )
    assert (left.label, right.part_id, right.merged_into_id) == ("1", rails.left, left.id)

    rails.undo(event_id)
    assert rails.now == before
    assert (right.label, right.part_id, right.merged_into_id) == ("1", rails.right, None)


def test_only_another_shape_gets_the_next_number(rails: Rails) -> None:
    longer = library.add_revision(rails.session, OWNER, NewRevision(rails.right, "2", use_now=True))
    library.set_preferred(rails.session, OWNER, rails.revisions[rails.right], True)
    library.add_revision(rails.session, OWNER, NewRevision(rails.left, "2", use_now=False))
    shapes = {**rails.shapes, longer: ("longer rail",)}
    library.merge_parts(rails.session, OWNER, rails.right, rails.left, shapes=shapes)
    moved = rails.session.get_one(Revision, longer)

    assert (moved.label, moved.merged_into_id) == ("3", None)


def test_the_good_pieces_of_both_parts_count(rails: Rails) -> None:
    for part_id, good in ((rails.left, 3), (rails.right, 5)):
        attempt_id = uuid4()
        fact = PrintFact(
            attempt_id, rails.revisions[part_id], PrintOutcome.SUCCESS, good, good, 0, utc_now()
        )
        library.record_prints(rails.session, attempt_id, [fact])

    def good_of(part_id: UUID) -> int | None:
        best = standings_of(rails.session, [part_id])[part_id].best
        assert best is not None

        return best.copies.good

    event_id = library.merge_parts(
        rails.session, OWNER, rails.right, rails.left, shapes=rails.shapes
    )
    assert good_of(rails.left) == 8

    # A repeat of the good print of one of them is one of both now.
    kept_id = rails.revisions[rails.left]
    assert library.last_good_prints(rails.session, [kept_id]).keys() == {kept_id}

    rails.undo(event_id)
    assert (good_of(rails.left), good_of(rails.right)) == (3, 5)


def test_a_merged_revision_is_shown_as_the_one_that_stays(rails: Rails) -> None:
    left_id, right_id = rails.revisions[rails.left], rails.revisions[rails.right]
    stored = library.store_file(rails.session, BytesIO(b"rail"))
    library.attach_file(
        rails.session,
        OWNER,
        NewModelFile(rails.model_id, right_id, stored.id, "right.stl", FileRole.MODEL),
    )
    library.merge_parts(rails.session, OWNER, rails.right, rails.left, shapes=rails.shapes)
    page = library.model_page(rails.session, rails.model_id)

    assert right_id not in {one.id for one in page.revisions}
    assert next(one for one in page.revisions if one.id == left_id).has_file
    [file] = library.files_of_page(rails.session, rails.model_id)
    assert (file.revision_id, file.part_name) == (left_id, "Rail L")
    ref = library.revision_refs(rails.session, [right_id])[right_id]
    assert (ref.revision_id, ref.revision_label) == (right_id, "1")

    [context] = [
        revision
        for part in library.model_context(rails.session, rails.model_id).parts
        if part.part_id == rails.left
        for revision in part.revisions
    ]
    assert [one.revision_id for one in context.refs] == [left_id, right_id]

    with pytest.raises(ConflictError) as refused:
        library.set_preferred(rails.session, OWNER, right_id, True)

    assert refused.value.code == "revision_merged"

    # A print from before the merge still names the other one.
    library.record_fit(
        rails.session, OWNER, FitNote(right_id, FitResult.FIT_CONFIRMED, None, local_today())
    )
    assert rails.session.get_one(Revision, left_id).fit == FitResult.FIT_CONFIRMED


def test_only_parts_with_the_same_known_shape_merge(rails: Rails) -> None:
    with pytest.raises(ConflictError) as different:
        library.merge_parts(rails.session, OWNER, rails.frame, rails.left, shapes=rails.shapes)

    with pytest.raises(ConflictError) as unknown:
        library.merge_parts(rails.session, OWNER, rails.right, rails.left, shapes={})

    assert (different.value.code, unknown.value.code) == ("different_shapes", "shape_unknown")
    assert len(rails.now) == 3


@pytest.mark.parametrize("target_fits", [False, True])
def test_the_fit_comes_from_the_other_part_only_without_an_answer(
    rails: Rails, target_fits: bool
) -> None:
    def note(part_id: UUID, verdict: FitResult) -> None:
        library.record_fit(
            rails.session, OWNER, FitNote(rails.revisions[part_id], verdict, None, local_today())
        )

    note(rails.right, FitResult.POOR_FIT)

    if target_fits:
        note(rails.left, FitResult.FIT_CONFIRMED)

    library.merge_parts(rails.session, OWNER, rails.right, rails.left, shapes=rails.shapes)
    ref = library.revision_refs(rails.session, [rails.revisions[rails.left]])

    assert ref[rails.revisions[rails.left]].fit is (
        FitResult.FIT_CONFIRMED if target_fits else FitResult.POOR_FIT
    )


def test_a_choice_of_the_owner_goes_to_the_revision_that_stays(rails: Rails) -> None:
    """D10: revisions with the same shape become one, and fit follows the part merged into."""
    chosen_id = library.add_revision(
        rails.session, OWNER, NewRevision(rails.right, "2", use_now=True)
    )
    library.set_preferred(rails.session, OWNER, chosen_id, True)
    library.record_fit(
        rails.session, OWNER, FitNote(chosen_id, FitResult.FIT_CONFIRMED, None, local_today())
    )
    chosen, kept = (
        rails.session.get_one(Revision, one) for one in (chosen_id, rails.revisions[rails.left])
    )
    chosen_at = chosen.preferred_at
    assert chosen_at is not None
    assert (kept.preferred_at, kept.fit) == (None, FitResult.UNTESTED)

    def in_use_of(part_id: UUID) -> UUID:
        best = standings_of(rails.session, [part_id])[part_id].best
        assert best is not None

        return best.revision.id

    event_id = library.merge_parts(
        rails.session,
        OWNER,
        rails.right,
        rails.left,
        shapes={**rails.shapes, chosen_id: ("rail",)},
    )
    assert in_use_of(rails.left) == kept.id
    assert (chosen.merged_into_id, chosen.preferred_at) == (kept.id, None)
    assert (kept.preferred_at, kept.kept_by_app) == (chosen_at, False)
    assert (kept.fit, chosen.fit) == (FitResult.FIT_CONFIRMED, FitResult.UNTESTED)

    rails.undo(event_id)
    assert (in_use_of(rails.left), in_use_of(rails.right)) == (kept.id, chosen_id)
    assert (kept.preferred_at, chosen.preferred_at) == (None, chosen_at)
    assert (kept.fit, chosen.fit) == (FitResult.UNTESTED, FitResult.FIT_CONFIRMED)


# --- Splitting ------------------------------------------------------------------------------------


def test_a_split_makes_one_part_per_plate_and_can_be_undone(rails: Rails) -> None:
    before = rails.now
    done = library.split_by_plate(
        rails.session,
        OWNER,
        rails.right,
        [PartOfPlate("Rail R 03", 2), PartOfPlate("Rail R 07", 2), PartOfPlate("Rail R 08", 1)],
    )

    assert {name: number for name, (number, _) in rails.now.items() if name != "Frame"} == {
        "Rail L": 3,
        "Rail R 03": 2,
        "Rail R 07": 2,
        "Rail R 08": 1,
    }
    refs = library.revision_refs(rails.session, done.revision_ids)
    assert [refs[one].part_id for one in done.revision_ids] == done.part_ids

    rails.undo(done.event_id)
    assert rails.now == before
    # What still refers to a copy is about the part it came from.
    refs = library.revision_refs(rails.session, done.revision_ids)
    assert {ref.part_id for ref in refs.values()} == {rails.right}


def test_a_printed_part_is_not_split(rails: Rails) -> None:
    attempt_id = uuid4()
    fact = PrintFact(attempt_id, rails.revisions[rails.right], PrintOutcome.FAILED, 1, 0, 1, None)
    library.record_prints(rails.session, attempt_id, [fact])

    with pytest.raises(ConflictError) as refused:
        library.split_by_plate(
            rails.session, OWNER, rails.right, [PartOfPlate("a", 1), PartOfPlate("b", 1)]
        )

    assert refused.value.code == "already_printed"


# --- "Edit parts" ---------------------------------------------------------------------------------


def test_everything_on_the_form_is_one_entry_with_one_undo(rails: Rails) -> None:
    before = rails.now
    edits = rails.edits(
        Rail_L={"quantity": 8, "name": "Drive rail"},
        Rail_R={"merge_into_id": rails.left},
        Frame={"kind": PartKind.OPTIONAL},
    )
    entries = select(ActivityRecord.id)
    known = set(rails.session.scalars(entries))
    event_id = rails.save([*edits, PartEdit(None, None, "Clip test", 2, PartKind.TEST)])

    assert rails.now == {
        "Drive rail": (8, "needed"),
        "Frame": (1, "optional"),
        "Clip test": (2, "test"),
    }
    assert set(rails.session.scalars(entries)) - known == {event_id}

    rails.undo(event_id)
    assert rails.now == before


def test_saving_the_form_unchanged_writes_nothing(rails: Rails) -> None:
    assert rails.save(rails.edits()) is None


def test_two_parts_can_swap_their_names(rails: Rails) -> None:
    rails.save(rails.edits(Rail_L={"name": "Rail R"}, Rail_R={"name": "Rail L"}))

    assert rails.now["Rail L"] == (5, "needed")


@pytest.mark.parametrize(
    ("changed", "code"),
    [
        ({"Rail_L": {"name": "frame"}}, "name_taken"),
        ({"Rail_L": {"version": 99}}, "changed_elsewhere"),
        ({"Rail_L": {"quantity": 1000}}, "invalid_input"),
        (
            {one: {"is_removed": True} for one in ("Rail_L", "Rail_R", "Frame")},
            "last_part",
        ),
    ],
)
def test_a_form_that_cannot_be_saved(
    rails: Rails, changed: dict[str, dict[str, object]], code: str
) -> None:
    with pytest.raises(DomainError) as refused:
        rails.save(rails.edits(**changed))

    assert refused.value.code == code


def test_a_part_that_another_device_added_refuses_the_form(rails: Rails) -> None:
    edits = rails.edits()
    library.add_part(rails.session, OWNER, NewPart(rails.model_id, "Lid"))

    with pytest.raises(ConflictError) as refused:
        rails.save(edits)

    assert refused.value.code == "changed_elsewhere"


# --- Colours --------------------------------------------------------------------------------------


def _colours(rails: Rails) -> dict[str | None, list[str | None] | None]:
    parts = rails.session.scalars(select(Part).where(Part.model_id == rails.model_id))

    return {
        part.name: None
        if part.filaments is None
        else [Filament(**one).colour_name for one in part.filaments]
        for part in parts
    }


def test_one_part_of_the_group_changes_all_of_it(rails: Rails) -> None:
    group = [rails.left, rails.frame]
    part_colours.set_matching_group(
        rails.session, OWNER, rails.model_id, group, [BLACK, WHITE], changes_colours=True
    )
    again = part_colours.set_matching_group(
        rails.session, OWNER, rails.model_id, group, [BLACK, WHITE], changes_colours=True
    )
    assert again is None

    version = rails.session.get_one(Part, rails.left).version
    event_id = part_colours.set_colours(rails.session, OWNER, rails.left, [WHITE], version)
    assert _colours(rails) == {"Rail L": ["White"], "Frame": ["White"], "Rail R": None}

    rails.undo(event_id)
    assert _colours(rails)["Frame"] == ["Black", "White"]


def test_a_group_has_two_parts_and_no_test_prints(rails: Rails) -> None:
    library.update_part(rails.session, OWNER, rails.frame, kind=PartKind.TEST)

    for group in ([rails.left], [rails.left, rails.frame]):
        with pytest.raises(InvalidInputError):
            part_colours.set_matching_group(
                rails.session, OWNER, rails.model_id, group, None, changes_colours=False
            )


def test_a_part_outside_the_group_keeps_its_own_colours(rails: Rails) -> None:
    version = rails.session.get_one(Part, rails.left).version
    part_colours.set_colours(rails.session, OWNER, rails.left, [BLACK], version)

    assert _colours(rails) == {"Rail L": ["Black"], "Rail R": None, "Frame": None}


# --- The picture ----------------------------------------------------------------------------------


def _pictures(rails: Rails) -> dict[str, UUID]:
    files = {}

    for name in ("a.png", "b.jpg", "c.stl"):
        stored = library.store_file(rails.session, BytesIO(name.encode()))
        new = NewModelFile(rails.model_id, None, stored.id, name, FileRole.IMAGE)
        files[name] = library.attach_file(rails.session, OWNER, new)

    return files


def _covers(rails: Rails) -> list[str]:
    chosen = select(ModelFile.display_name).where(ModelFile.is_cover)

    return list(rails.session.scalars(chosen))


def test_the_owner_chooses_the_picture_of_the_model(rails: Rails) -> None:
    files = _pictures(rails)
    event_id = part_colours.set_cover(rails.session, OWNER, rails.model_id, files["a.png"])
    assert _covers(rails) == ["a.png"]

    rails.undo(event_id)
    assert _covers(rails) == []

    for name in ("a.png", "b.jpg"):
        part_colours.set_cover(rails.session, OWNER, rails.model_id, files[name])

    assert _covers(rails) == ["b.jpg"]

    with pytest.raises(ConflictError):
        part_colours.set_cover(rails.session, OWNER, rails.model_id, files["c.stl"])


def test_undoing_another_picture_brings_the_first_one_back(rails: Rails) -> None:
    files = _pictures(rails)
    part_colours.set_cover(rails.session, OWNER, rails.model_id, files["a.png"])
    event_id = part_colours.set_cover(rails.session, OWNER, rails.model_id, files["b.jpg"])
    rails.undo(event_id)

    assert _covers(rails) == ["a.png"]


def test_undoing_swapped_names_swaps_them_back(rails: Rails) -> None:
    before = rails.now
    rails.undo(rails.save(rails.edits(Rail_L={"name": "Rail R"}, Rail_R={"name": "Rail L"})))

    assert rails.now == before


# --- Which revision was in use --------------------------------------------------------------------


def test_the_revision_of_then_and_not_the_one_of_now(rails: Rails) -> None:
    first = rails.revisions[rails.frame]
    second = library.add_revision(rails.session, OWNER, NewRevision(rails.frame, "2"))
    now = utc_now()

    for revision_id, days in ((first, 10), (second, 4)):
        rails.session.get_one(Revision, revision_id).created_at = now - timedelta(days=days)

    rails.session.flush()

    def used(days: int) -> UUID:
        at = now - timedelta(days=days)

        return library.revisions_in_use_at(rails.session, [rails.frame], at)[rails.frame]

    assert (used(20), used(6), used(2)) == (first, first, second)

    # Back to the first one, just now: the prints of before that were of the second.
    library.set_preferred(rails.session, OWNER, second, True)
    library.set_preferred(rails.session, OWNER, first, True)
    assert (used(6), used(2), used(-1)) == (first, second, first)


class Then:
    """A part of which the second revision was added before it was printed."""

    def __init__(self, rails: Rails, use_now: bool | None) -> None:
        self.session, self.part_id = rails.session, rails.frame
        self.first = rails.revisions[rails.frame]
        self.second = library.add_revision(
            self.session, OWNER, NewRevision(self.part_id, "2", use_now=use_now)
        )
        self.printed_at = utc_now()

    def used(self) -> UUID | None:
        """The one in use when it was printed: after what is above, before what follows."""
        self.session.flush()
        found = library.revisions_in_use_at(self.session, [self.part_id], self.printed_at)

        return found.get(self.part_id)


def test_a_choice_from_after_the_print_says_nothing_about_it(rails: Rails) -> None:
    """Revision 2 came into use without an answer, so by the rule."""
    then = Then(rails, use_now=None)
    event_id = library.set_preferred(then.session, OWNER, then.first, True)
    assert then.used() == then.second

    rails.undo(event_id)
    assert then.used() == then.second


def test_a_revision_that_was_only_added_was_never_in_use(rails: Rails) -> None:
    then = Then(rails, use_now=False)
    library.add_revision(then.session, OWNER, NewRevision(then.part_id, "3", use_now=True))

    assert then.used() == then.first


def test_a_later_verdict_says_nothing_about_an_earlier_print(rails: Rails) -> None:
    then = Then(rails, use_now=None)
    fits = FitNote(then.first, FitResult.FIT_CONFIRMED, None, local_today())
    library.record_fit(then.session, OWNER, fits)

    assert then.used() == then.second


def test_a_deleted_revision_gives_no_answer(rails: Rails) -> None:
    then = Then(rails, use_now=None)
    library.delete_revision(then.session, OWNER, then.second)

    assert then.used() is None
