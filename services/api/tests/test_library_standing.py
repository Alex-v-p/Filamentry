"""The facts behind the status line of a tile (D1, "Tile"), a case per line the library can give."""

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.library import service as library
from filamentry.library.contracts import (
    DerivativeKind,
    FileRole,
    FitNote,
    FitResult,
    FitState,
    GeometryFacts,
    LibraryQuery,
    NewModel,
    NewModelFile,
    NewPart,
    NewRevision,
    PartKind,
    PrintFact,
    PrintOutcome,
    PrintResult,
    SizeMm,
    UnknownContentsPrint,
)
from filamentry.library.models import Model, Revision
from filamentry.library.revisions import local_today
from filamentry.library.schemas_browse import ModelStanding, ModelSummary, PreviewState, TroubleKind

pytestmark = pytest.mark.postgres

GOOD, FAILED = PrintOutcome.SUCCESS, PrintOutcome.FAILED


def on(day: int, month: int = 12) -> datetime:
    return datetime(2025, month, day, 12, tzinfo=UTC)


class Design:
    """A model with these parts, or a simple one, each part with its revisions."""

    def __init__(self, session: Session, *parts: str, revisions: Sequence[str] = ("1",)) -> None:
        self.session = session
        created = library.create_model(session, OWNER, NewModel("Case"))
        self.id = created.model_id
        self.parts = {
            name: library.add_part(session, OWNER, NewPart(self.id, name)) for name in parts
        } or {"": created.part_id}
        self.revisions = {
            (part, label): library.add_revision(session, OWNER, NewRevision(part_id, label))
            for part, part_id in self.parts.items()
            for label in revisions
        }

    def printed(
        self,
        part: str,
        outcome: PrintOutcome,
        at: datetime,
        *,
        revision: str = "1",
        good: int | None = None,
        failed: int | None = None,
        simulated: bool = False,
    ) -> UUID:
        attempt_id = uuid4()

        if good is None and failed is None:
            good, failed = (1, 0) if outcome is GOOD else (0, 1)

        fact = PrintFact(
            attempt_id,
            self.revisions[part, revision],
            outcome,
            copies=None,
            copies_good=good,
            copies_failed=failed,
            finished_at=at,
            simulated=simulated,
        )
        library.record_prints(self.session, attempt_id, [fact])

        return attempt_id

    def printed_something(self, outcome: PrintOutcome, at: datetime) -> None:
        attempt_id = uuid4()
        unknown = UnknownContentsPrint(attempt_id, self.id, outcome, at)
        library.record_prints(self.session, attempt_id, [], unknown_contents=[unknown])

    def fits(
        self, part: str, verdict: FitResult, revision: str = "1", note: str | None = None
    ) -> None:
        fit_note = FitNote(self.revisions[part, revision], verdict, note, local_today())
        library.record_fit(self.session, OWNER, fit_note)

    def attach(self, content: bytes, part: str | None = "", revision: str = "1") -> UUID:
        stored = library.store_file(self.session, BytesIO(content))
        library.attach_file(
            self.session,
            OWNER,
            NewModelFile(
                self.id,
                None if part is None else self.revisions[part, revision],
                stored.id,
                "case.stl",
                FileRole.MODEL,
            ),
        )

        return stored.id

    @property
    def summary(self) -> ModelSummary:
        [summary] = library.model_summaries(self.session, [self.id])

        return summary

    @property
    def standing(self) -> ModelStanding:
        return self.summary.standing


def cube(side: int = 10, *, is_closed: bool | None = None) -> GeometryFacts:
    return GeometryFacts(Decimal(side), Decimal(side), Decimal(side), "mm", None, 12, 1, is_closed)


# --- Several parts, in the order of the list "No build under way" -------------------------------


def test_1_a_problem_in_the_file_of_a_needed_part(session: Session) -> None:
    case = Design(session, "Lid", "Base")
    closed = case.attach(b"lid", "Lid")
    library.record_geometry(session, closed, cube(is_closed=True))
    broken = case.attach(b"base", "Base")

    assert case.standing.has_holes is None

    library.record_geometry(session, broken, cube(is_closed=False))
    assert case.standing.has_holes is True

    library.record_parse_problem(session, case.attach(b"noise", "Base"), "Couldn't read this file.")
    assert case.standing.unreadable_file


def test_6_only_optional_parts(session: Session) -> None:
    case = Design(session, "Nut holder")
    library.update_part(session, OWNER, case.parts["Nut holder"], kind=PartKind.OPTIONAL)
    case.fits("Nut holder", FitResult.FIT_CONFIRMED)

    assert (case.standing.needed_parts, case.standing.in_use) == (0, [])
    assert not case.summary.proven


def test_7_all_parts_fit_and_test_prints_do_not_count(session: Session) -> None:
    case = Design(session, "Lid", "Base", "Clip test")
    library.update_part(session, OWNER, case.parts["Clip test"], kind=PartKind.TEST)
    case.printed("Clip test", FAILED, on(1))
    case.fits("Lid", FitResult.FIT_CONFIRMED)

    assert (case.standing.parts_fitting, case.standing.needed_parts) == (1, 2)
    assert library.ranked_models(session, LibraryQuery(fits=(FitState.FITS,))).model_ids == ()

    case.fits("Base", FitResult.FIT_CONFIRMED)

    assert (case.standing.parts_fitting, case.standing.parts_failed) == (2, 0)
    assert library.ranked_models(session, LibraryQuery(fits=(FitState.FITS,))).model_ids == (
        case.id,
    )


def test_8_a_failure_counts_until_a_newer_good_print(session: Session) -> None:
    case = Design(session, "Lid", "Base")
    case.printed("Base", GOOD, on(1))
    case.printed("Lid", FAILED, on(2))
    assert (case.standing.parts_failed, case.standing.parts_printed) == (1, 1)

    case.printed("Lid", GOOD, on(3))
    assert (case.standing.parts_failed, case.standing.parts_printed) == (0, 2)


def test_8_a_bad_piece_in_a_partly_good_print_is_a_failure(session: Session) -> None:
    case = Design(session, "Rail", "Base")
    case.printed("Rail", GOOD, on(1), good=1, failed=1)

    assert (case.standing.parts_failed, case.standing.parts_printed) == (1, 1)
    assert (case.standing.good_prints, case.standing.last_result) == (0, PrintResult.PARTLY_GOOD)


def test_8_a_failure_of_a_revision_that_is_not_in_use_does_not_count(session: Session) -> None:
    case = Design(session, "Lid", "Base", revisions=("1", "2"))
    case.fits("Lid", FitResult.FIT_CONFIRMED, "1")
    library.set_preferred(session, OWNER, case.revisions["Lid", "1"], True)
    case.printed("Lid", FAILED, on(2), revision="2")

    assert case.standing.in_use[0].revision_label == "1"
    assert (case.standing.parts_failed, case.standing.parts_fitting) == (0, 1)


def test_a_failed_print_without_a_verdict_is_failed_so_far(session: Session) -> None:
    case = Design(session)
    failed_so_far = LibraryQuery(fits=(FitState.POOR_OR_FAILED,))
    assert library.ranked_models(session, failed_so_far).model_ids == ()

    case.printed("", FAILED, on(1))

    assert library.ranked_models(session, failed_so_far).model_ids == (case.id,)


def test_9_a_failed_print_of_unknown_parts(session: Session) -> None:
    case = Design(session, "Lid", "Base")
    case.printed_something(FAILED, on(2))
    assert case.standing.failed_unknown_contents

    case.printed("Lid", GOOD, on(3))
    assert not case.standing.failed_unknown_contents


def test_10_a_part_that_fits_poorly(session: Session) -> None:
    case = Design(session, "Lid", "Base")
    case.fits("Lid", FitResult.POOR_FIT)
    case.printed("Lid", GOOD, on(3))

    # Only a revision that fits makes up for it.
    assert case.standing.parts_poor_fit == 1


def test_11_no_file(session: Session) -> None:
    case = Design(session, "Lid", "Base")
    assert (case.standing.has_file, case.summary.preview_state) == (False, PreviewState.NO_FILE)

    case.attach(b"case", None)
    assert (case.standing.has_file, case.summary.preview_state) == (True, PreviewState.MAKING)


def test_12_the_five_forms_of_printed_parts(session: Session) -> None:
    case = Design(session, "Rail", "Base")
    library.update_part(session, OWNER, case.parts["Rail"], quantity=2)

    def told() -> tuple[int, bool, int, int]:
        now = case.standing

        return (
            now.parts_printed,
            now.pieces_missing,
            now.plates_unknown_contents,
            now.good_prints,
        )

    case.printed_something(GOOD, on(1))
    assert told() == (0, False, 1, 1)  # "Printed, parts unknown"

    case.printed("Base", GOOD, on(2))
    assert told() == (1, False, 1, 2)  # "1 of 2 parts printed, unknown for 1 plate"

    case.printed("Rail", GOOD, on(3))
    assert told() == (2, True, 1, 3)  # "All parts printed at least once"

    case.printed("Rail", GOOD, on(4))
    assert told() == (2, False, 1, 4)


def test_12_a_print_of_an_older_revision_does_not_count(session: Session) -> None:
    case = Design(session, "Lid", "Base", revisions=("1", "2"))
    case.printed("Lid", GOOD, on(1), revision="1")

    # "0 of 2 parts printed": revision 2 is in use.
    assert (case.standing.parts_printed, case.standing.good_prints) == (0, 1)
    assert case.standing.plates_unknown_contents == 0


def test_12_a_piece_that_was_marked_as_failed_later_does_not_count(session: Session) -> None:
    case = Design(session, "Lid", "Base")
    attempt_id = case.printed("Lid", GOOD, on(1))
    assert case.standing.parts_printed == 1

    revision_id = case.revisions["Lid", "1"]
    marked = PrintFact(attempt_id, revision_id, GOOD, 1, 0, 1, on(1))
    library.record_prints(session, attempt_id, [marked])

    assert (case.standing.parts_printed, case.standing.parts_failed) == (0, 1)


def test_13_other_prints_only(session: Session) -> None:
    case = Design(session)
    case.printed("", FAILED, on(1))
    case.printed("", PrintOutcome.CANCELLED, on(2), good=0, failed=0)

    assert case.standing.last_result is PrintResult.CANCELLED


def test_14_only_the_newer_model_says_that_the_file_is_the_same(session: Session) -> None:
    older, newer = Design(session), Design(session)
    older.attach(b"same")
    newer.attach(b"same")
    [garden] = [library.create_collection(session, OWNER, "Garden").id]
    library.bulk_collections(session, OWNER, [older.id], [garden], [])

    assert older.standing.same_file_as == []
    [same] = newer.standing.same_file_as
    assert (same.model_id, same.collections) == (older.id, ["Garden"])

    library.set_archived(session, OWNER, older.id, True)
    assert newer.standing.same_file_as == []


def test_15_never_printed(session: Session) -> None:
    standing = Design(session, "Lid", "Base").standing

    assert (standing.last_result, standing.good_prints, standing.parts_printed) == (None, 0, 0)


# --- One part -----------------------------------------------------------------------------------


def test_the_revision_in_use_when_everything_failed_is_the_newest(session: Session) -> None:
    case = Design(session, revisions=("r1", "r2"))
    case.printed("", FAILED, on(1), revision="r1")
    [part] = case.standing.in_use
    assert part.trouble is not None
    # "r1 failed, r2 not tested"
    assert (part.trouble.kind, part.trouble.revision_label) == (TroubleKind.FAILED, "r1")
    assert (part.revision_label, part.trouble.next_revision_label) == ("r2", "r2")

    case.printed("", FAILED, on(2), revision="r2")
    [part] = case.standing.in_use
    assert part.trouble is not None
    # "Last print failed": there is no newer revision.
    assert (part.revision_label, part.trouble.next_revision_label) == ("r2", None)


def test_a_good_print_later_makes_up_for_a_failure(session: Session) -> None:
    """Failed in November and printed Good in December, without a fit: "Printed once"."""
    case = Design(session)
    case.printed("", FAILED, on(20, month=11))
    case.printed("", GOOD, on(5))

    [part] = case.standing.in_use
    assert (part.trouble, part.has_failed, case.standing.good_prints) == (None, False, 1)


def test_a_poor_fit_stays_until_a_revision_fits(session: Session) -> None:
    case = Design(session, revisions=("a", "b"))
    case.fits("", FitResult.POOR_FIT, "a")
    case.printed("", GOOD, on(5), revision="b")
    [part] = case.standing.in_use
    assert part.trouble is not None
    assert (part.trouble.kind, part.trouble.revision_label) == (TroubleKind.POOR_FIT, "a")

    case.fits("", FitResult.FIT_CONFIRMED, "b")
    assert case.standing.in_use[0].trouble is None


def avoided(case: Design) -> list[tuple[str, TroubleKind, str | None]]:
    return [(one.revision_label, one.kind, one.note) for one in case.summary.avoid]


def test_a_newer_fit_hides_no_revision_to_avoid(session: Session) -> None:
    case = Design(session, revisions=("a", "b"))
    case.fits("", FitResult.POOR_FIT, "a", note="Lip did not sit flat")
    case.fits("", FitResult.FIT_CONFIRMED, "b")

    assert case.standing.in_use[0].trouble is None
    assert avoided(case) == [("a", TroubleKind.POOR_FIT, "Lip did not sit flat")]


def test_a_failure_after_a_good_print_is_to_be_avoided(session: Session) -> None:
    case = Design(session)
    case.printed("", GOOD, on(1))
    case.printed("", FAILED, on(2))

    assert case.standing.in_use[0].trouble is not None
    assert avoided(case) == [("1", TroubleKind.FAILED, None)]


def test_a_newer_revision_that_fits_hides_no_failure_of_an_old_one(session: Session) -> None:
    case = Design(session, revisions=("a", "b"))
    case.printed("", GOOD, on(1), revision="a")
    case.printed("", FAILED, on(2), revision="a")
    case.printed("", GOOD, on(3), revision="b")
    case.fits("", FitResult.FIT_CONFIRMED, "b")

    assert avoided(case) == [("a", TroubleKind.FAILED, None)]


def test_a_partly_good_print_is_a_failure_to_avoid(session: Session) -> None:
    case = Design(session)
    case.printed("", GOOD, on(1), good=1, failed=1)

    assert avoided(case) == [("1", TroubleKind.FAILED, None)]


def test_a_newer_good_print_ends_a_failed_verdict(session: Session) -> None:
    case = Design(session)
    case.printed("", FAILED, on(1))
    case.fits("", FitResult.FAILED, note="Came off the bed")
    # The verdict is as of today, so only a later print is newer than it.
    case.printed("", GOOD, datetime(2099, 1, 1, tzinfo=UTC))

    assert case.standing.in_use[0].trouble is None
    assert avoided(case) == []


def test_a_note_of_the_revision_is_marked_as_perhaps_no_reason(session: Session) -> None:
    case = Design(session, revisions=("a", "b"))
    session.execute(
        update(Revision)
        .where(Revision.id.in_(case.revisions.values()))
        .values(notes="2 mm chamfer added")
    )
    case.fits("", FitResult.POOR_FIT, "a", note="Lip did not sit flat")
    case.printed("", FAILED, on(1), revision="b")

    assert [(one.note, one.note_says_why) for one in case.summary.avoid] == [
        ("2 mm chamfer added", False),
        ("Lip did not sit flat", True),
    ]


def test_a_long_note_is_sent_as_one_short_line(session: Session) -> None:
    case = Design(session)
    case.fits("", FitResult.POOR_FIT, note="Too\n\ntight. " + "x" * 5_000)

    [row] = case.summary.avoid
    assert row.note is not None
    assert row.note.startswith("Too tight. xxx")
    assert (len(row.note), row.note[-1]) == (200, "\u2026")


def test_a_revision_to_avoid_names_its_part_when_there_are_several(session: Session) -> None:
    case = Design(session, "Lid", "Base")
    case.printed("Lid", FAILED, on(1))
    case.printed("Base", FAILED, on(1))

    assert sorted(one.part_name or "" for one in case.summary.avoid) == ["Base", "Lid"]


def test_the_revisions_to_avoid_are_the_newest_few(session: Session) -> None:
    case = Design(session, revisions=("a", "b", "c", "d"))

    for label in ("a", "b", "c", "d"):
        case.printed("", FAILED, on(1), revision=label)

    assert avoided(case) == [(label, TroubleKind.FAILED, None) for label in ("d", "c", "b")]


def test_a_revision_that_the_owner_says_fits_is_not_to_be_avoided(session: Session) -> None:
    case = Design(session)
    case.printed("", FAILED, on(1))
    case.fits("", FitResult.FIT_CONFIRMED)

    assert avoided(case) == []


def test_a_print_with_an_unknown_result_is_not_counted_as_printed(session: Session) -> None:
    case = Design(session)

    for day in (1, 2, 3):
        case.printed("", GOOD, on(day))

    attempt_id = case.printed("", PrintOutcome.UNKNOWN, on(4), good=0, failed=0)

    assert (case.standing.good_prints, case.standing.last_result) == (3, PrintResult.UNKNOWN)
    library.record_prints(session, attempt_id, [])
    assert case.standing.last_result is PrintResult.GOOD


def test_demo_prints_count_for_a_sample_model_only(session: Session) -> None:
    own, sample = Design(session), Design(session)
    session.execute(update(Model).where(Model.id == sample.id).values(is_demo=True))

    for case in (own, sample):
        case.printed("", GOOD, on(1))
        case.printed("", GOOD, on(2), simulated=True)

    assert (own.standing.good_prints, own.standing.demo_prints) == (1, 0)
    assert (sample.standing.good_prints, sample.standing.demo_prints) == (2, 1)


# --- Size and preview ---------------------------------------------------------------------------


def test_the_owners_size_counts_when_it_differs_from_the_file(session: Session) -> None:
    case = Design(session)
    library.record_geometry(session, case.attach(b"case"), cube(100))
    revision_id = case.revisions["", "1"]

    def measured(side: int) -> SizeMm | None:
        size = SizeMm(Decimal(side), Decimal(side), Decimal(side))
        library.set_revision_size(session, OWNER, revision_id, size)

        return case.summary.size_mm

    assert measured(104) == SizeMm(Decimal(100), Decimal(100), Decimal(100))
    assert measured(110) == SizeMm(Decimal(110), Decimal(110), Decimal(110))


def test_the_size_of_one_part_is_never_that_of_the_model(session: Session) -> None:
    case = Design(session, "Lid", "Base")
    library.record_geometry(session, case.attach(b"lid", "Lid"), cube(20))
    up_to_50 = LibraryQuery(max_size_mm=Decimal(50))

    assert case.summary.size_mm is None
    # The other part may be larger.
    assert library.ranked_models(session, up_to_50).model_ids == ()

    library.record_geometry(session, case.attach(b"base", "Base"), cube(50))
    assert library.ranked_models(session, up_to_50).model_ids == (case.id,)


def test_what_a_preview_waits_for(session: Session) -> None:
    case = Design(session)
    stored_id = case.attach(b"case")

    def shown() -> PreviewState:
        return case.summary.preview_state

    assert shown() == PreviewState.MAKING

    library.record_parse_problem(session, stored_id, "Couldn't read this file.")
    assert shown() == PreviewState.UNREADABLE

    library.record_geometry(session, stored_id, cube())
    library.record_parse_problem(session, stored_id, "The picture failed.")
    assert shown() == PreviewState.FAILED
    assert not case.standing.unreadable_file

    library.record_derivative(
        session, stored_id, DerivativeKind.THUMBNAIL, "imports/x.webp", "image/webp"
    )
    assert shown() == PreviewState.READY


def test_a_list_row_holds_the_other_names(session: Session) -> None:
    created = library.create_model(
        session, OWNER, NewModel("Split sleeve", aliases=("network cable", "Kabelmof"))
    )

    [summary] = library.model_summaries(session, [created.model_id])

    assert summary.other_names == ["Kabelmof", "network cable"]
