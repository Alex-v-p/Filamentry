"""Tag decisions, fit verdicts and print reports: repeats change nothing."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER, Actor, ActorType
from filamentry.activity.models import ActivityRecord
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.library import service as library
from filamentry.library.contracts import (
    FitNote,
    FitResult,
    ImportedPrint,
    LibraryQuery,
    NewModel,
    NewRevision,
    PrintFact,
    PrintOutcome,
    ResultChoice,
    SuggestionOrigin,
    TagSuggestion,
)
from filamentry.library.revisions import local_today
from filamentry.library.views import model_detail
from tests.test_library_parts import wait_until_blocked

pytestmark = pytest.mark.postgres

AUTOMATIC = Actor(ActorType.AI, "tagger")


@pytest.fixture
def model_id(session: Session) -> UUID:
    return library.create_model(session, OWNER, NewModel("Sleeve", tags=("PETG",))).model_id


def suggest(session: Session, model_id: UUID, tag: str) -> UUID:
    proposal_id = uuid4()
    library.suggest_tag(session, TagSuggestion(SuggestionOrigin.AI, model_id, tag, {}, proposal_id))

    return proposal_id


def tags(session: Session, model_id: UUID) -> dict[str, tuple[str, str | None]]:
    return {tag.tag: (tag.state, tag.applied_by) for tag in model_detail(session, model_id).tags}


def event_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(ActivityRecord)) or 0


def test_a_rejected_tag_does_not_come_back(session: Session, model_id: UUID) -> None:
    proposal_id = suggest(session, model_id, "Cable management")
    library.decide_tag(session, OWNER, proposal_id, accept=False)
    events = event_count(session)

    library.decide_tag(session, OWNER, proposal_id, accept=False)
    rerun = suggest(session, model_id, "cable  MANAGEMENT")
    library.decide_tag(session, AUTOMATIC, rerun, accept=True)

    assert tags(session, model_id) == {"PETG": ("manual", None)}
    assert event_count(session) == events


def test_an_automatic_tag_is_marked_and_can_be_undone(session: Session, model_id: UUID) -> None:
    proposal_id = suggest(session, model_id, "bracket")
    library.decide_tag(session, AUTOMATIC, proposal_id, accept=True)

    assert tags(session, model_id)["bracket"] == ("accepted", "automatic")

    library.remove_tag(session, OWNER, model_id, "bracket")
    library.decide_tag(session, AUTOMATIC, suggest(session, model_id, "bracket"), accept=True)

    assert "bracket" not in tags(session, model_id)


def test_filter_choices_mark_an_automatic_ai_tag_until_it_is_kept(
    session: Session, model_id: UUID
) -> None:
    proposal_id = suggest(session, model_id, "bracket")
    library.decide_tag(session, AUTOMATIC, proposal_id, accept=True)

    def origins() -> dict[str, str | None]:
        return {
            choice.label: choice.automatic_origin
            for choice in library.filter_choices(session, LibraryQuery()).tags
        }

    assert origins() == {"PETG": None, "bracket": "ai"}

    library.set_tag_lock(session, OWNER, model_id, "bracket", True)

    assert origins() == {"PETG": None, "bracket": None}


def test_proposals_never_change_the_owners_own_tags(session: Session, model_id: UUID) -> None:
    library.set_tag_lock(session, OWNER, model_id, "petg", True)
    proposal_id = suggest(session, model_id, "PETG")
    library.decide_tag(session, OWNER, proposal_id, accept=False)

    assert tags(session, model_id) == {"PETG": ("locked", None)}


def test_a_suggestion_says_whether_the_owner_still_has_to_decide(
    session: Session, model_id: UUID
) -> None:
    def is_open(tag: str) -> bool:
        return library.suggest_tag(
            session, TagSuggestion(SuggestionOrigin.AI, model_id, tag, {}, uuid4())
        )

    library.add_tag(session, OWNER, model_id, "bracket")
    library.remove_tag(session, OWNER, model_id, "bracket")

    assert is_open("wall mount")
    assert is_open("Wall Mount")
    assert not is_open("Bracket")
    assert not is_open("petg")


def test_a_suggested_tag_is_accepted_in_the_owners_spelling(
    session: Session, model_id: UUID
) -> None:
    proposal_id = suggest(session, model_id, "usb hub")

    with pytest.raises(InvalidInputError):
        library.decide_tag(session, OWNER, proposal_id, accept=True, spelling="USB cable")

    library.decide_tag(session, OWNER, proposal_id, accept=True, spelling="USB  Hub")

    assert tags(session, model_id)["USB Hub"] == ("accepted", "owner")


def test_an_accepted_description_never_replaces_a_newer_one(
    session: Session, model_id: UUID
) -> None:
    library.set_description(session, OWNER, model_id, "Suggested text", based_on=None)
    events = event_count(session)
    library.set_description(session, OWNER, model_id, "Suggested text", based_on=None)

    assert event_count(session) == events

    with pytest.raises(ConflictError) as refused:
        library.set_description(session, OWNER, model_id, "Older idea", based_on=None)

    assert refused.value.code == "changed_since_suggested"
    assert library.model_context(session, model_id).description == "Suggested text"


def test_the_latest_verdict_is_the_fit_and_a_repeat_is_ignored(
    session: Session, model_id: UUID
) -> None:
    part_id = library.parts_of(session, model_id)[0].part_id
    revision_id = library.add_revision(session, OWNER, NewRevision(part_id, "a"))
    later = FitNote(revision_id, FitResult.POOR_FIT, "Lip did not sit flat", date(2026, 2, 1))
    earlier = FitNote(revision_id, FitResult.FIT_CONFIRMED, None, date(2026, 1, 1))

    first = library.record_fit(session, OWNER, later)
    library.record_fit(session, OWNER, earlier)

    assert library.record_fit(session, OWNER, later) == first
    assert library.revision_refs(session, [revision_id])[revision_id].fit is FitResult.POOR_FIT


def test_an_earlier_verdict_can_be_given_again_on_the_same_day(
    session: Session, model_id: UUID
) -> None:
    part_id = library.parts_of(session, model_id)[0].part_id
    revision_id = library.add_revision(session, OWNER, NewRevision(part_id, "a"))

    def record(verdict: FitResult) -> UUID:
        return library.record_fit(
            session, OWNER, FitNote(revision_id, verdict, None, date(2026, 3, 1))
        )

    first = record(FitResult.FIT_CONFIRMED)
    record(FitResult.POOR_FIT)
    third = record(FitResult.FIT_CONFIRMED)

    assert third != first
    assert record(FitResult.FIT_CONFIRMED) == third
    assert library.revision_refs(session, [revision_id])[revision_id].fit is FitResult.FIT_CONFIRMED


def test_a_verdict_cannot_be_dated_in_the_future(session: Session, model_id: UUID) -> None:
    part_id = library.parts_of(session, model_id)[0].part_id
    revision_id = library.add_revision(session, OWNER, NewRevision(part_id, "a"))
    tomorrow = local_today() + timedelta(days=1)

    with pytest.raises(InvalidInputError):
        library.record_fit(session, OWNER, FitNote(revision_id, FitResult.POOR_FIT, None, tomorrow))


def test_a_repeated_accept_does_not_bring_a_removed_tag_back(
    session: Session, model_id: UUID
) -> None:
    proposal_id = suggest(session, model_id, "bracket")
    library.decide_tag(session, OWNER, proposal_id, accept=True)
    library.remove_tag(session, OWNER, model_id, "bracket")
    events = event_count(session)

    library.decide_tag(session, OWNER, proposal_id, accept=True)

    assert "bracket" not in tags(session, model_id)
    assert event_count(session) == events


def test_a_suggestion_that_is_older_than_the_owners_edit_is_refused(
    session: Session, model_id: UUID
) -> None:
    proposal_id = suggest(session, model_id, "bracket")
    library.remove_tag(session, OWNER, model_id, "bracket")

    with pytest.raises(ConflictError) as refused:
        library.decide_tag(session, OWNER, proposal_id, accept=True)

    assert refused.value.code == "changed_since_suggested"
    assert "bracket" not in tags(session, model_id)


def test_the_owner_can_change_their_mind_about_a_suggestion(
    session: Session, model_id: UUID
) -> None:
    proposal_id = suggest(session, model_id, "bracket")
    library.decide_tag(session, OWNER, proposal_id, accept=False)
    library.decide_tag(session, OWNER, proposal_id, accept=True)

    assert tags(session, model_id)["bracket"] == ("accepted", "owner")


def test_simulated_prints_are_shown_but_prove_and_disprove_nothing(
    session: Session, model_id: UUID
) -> None:
    part_id = library.parts_of(session, model_id)[0].part_id
    revision_id = library.add_revision(session, OWNER, NewRevision(part_id, "a"))
    attempt_id = uuid4()
    fact = PrintFact(
        attempt_id,
        revision_id,
        PrintOutcome.FAILED,
        copies=1,
        copies_good=0,
        copies_failed=1,
        finished_at=None,
        material="PETG",
        simulated=True,
    )
    library.record_prints(session, attempt_id, [fact])

    [summary] = library.model_summaries(session, [model_id])
    [part] = model_detail(session, model_id).parts
    [revision] = part.revisions

    assert (summary.standing.good_prints, summary.standing.last_result) == (0, None)
    assert summary.last_print is None
    assert part.best_revision_id == revision_id
    assert [record.simulated for record in revision.prints] == [True]
    assert (revision.copies.failed, revision.copies.simulated_prints) == (0, 1)

    for query in (
        LibraryQuery(last_results=(ResultChoice.FAILED,)),
        LibraryQuery(materials=("petg",)),
    ):
        assert library.search(session, query) == ([], 0)


def test_copy_totals_with_an_unchecked_print_are_unknown(session: Session, model_id: UUID) -> None:
    part_id = library.parts_of(session, model_id)[0].part_id
    revision_id = library.add_revision(session, OWNER, NewRevision(part_id, "a"))

    for good, failed in ((2, 1), (None, None)):
        attempt_id = uuid4()
        library.record_prints(
            session,
            attempt_id,
            [PrintFact(attempt_id, revision_id, PrintOutcome.SUCCESS, 4, good, failed, None)],
        )

    copies = model_detail(session, model_id).parts[0].revisions[0].copies

    assert (copies.good, copies.failed) == (None, None)
    assert (copies.confirmed_good, copies.confirmed_failed) == (2, 1)


def test_imported_history_is_part_of_the_evidence(session: Session, model_id: UUID) -> None:
    part_id = library.parts_of(session, model_id)[0].part_id
    revision_id = library.add_revision(session, OWNER, NewRevision(part_id, "r1"))
    imported = ImportedPrint(revision_id, PrintOutcome.FAILED, grams=Decimal("23.1"))
    library.record_imported_print(session, imported)

    [revision] = library.model_context(session, model_id).parts[0].revisions

    assert revision.imported_prints == (imported,)


def test_two_first_reports_of_one_attempt_at_the_same_time_are_one(
    session_factory: sessionmaker[Session],
) -> None:
    with unit_of_work(session_factory) as session:
        part_id = library.create_model(session, OWNER, NewModel("Clip")).part_id
        revision_id = library.add_revision(session, OWNER, NewRevision(part_id, "a"))

    attempt_id = uuid4()
    fact = PrintFact(attempt_id, revision_id, PrintOutcome.SUCCESS, 1, 1, 0, None)

    def report() -> None:
        with unit_of_work(session_factory) as other:
            library.record_prints(other, attempt_id, [fact])

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as first:
            library.record_prints(first, attempt_id, [fact])
            second = pool.submit(report)
            wait_until_blocked(session_factory)

        second.result(timeout=10)


def test_an_attempt_report_replaces_the_earlier_one(session: Session, model_id: UUID) -> None:
    part_id = library.parts_of(session, model_id)[0].part_id
    revision_id = library.add_revision(session, OWNER, NewRevision(part_id, "a"))
    attempt_id = uuid4()
    fact = PrintFact(
        attempt_id,
        revision_id,
        PrintOutcome.SUCCESS,
        copies=1,
        copies_good=None,
        copies_failed=None,
        finished_at=None,
        grams=Decimal("12.7"),
    )
    library.record_prints(session, attempt_id, [fact])
    events = event_count(session)
    library.record_prints(session, attempt_id, [fact])

    assert event_count(session) == events

    [revision] = model_detail(session, model_id).parts[0].revisions

    assert (len(revision.prints), revision.copies.prints_without_counts) == (1, 1)

    library.record_prints(session, attempt_id, [])

    assert model_detail(session, model_id).parts[0].revisions[0].prints == []


def test_imported_history_is_added_once(session: Session, model_id: UUID) -> None:
    part_id = library.parts_of(session, model_id)[0].part_id
    revision_id = library.add_revision(session, OWNER, NewRevision(part_id, "r1"))
    imported = ImportedPrint(revision_id, PrintOutcome.FAILED, grams=Decimal("23.1"))

    library.record_imported_print(session, imported)
    library.record_imported_print(session, imported)

    [recorded] = model_detail(session, model_id).parts[0].revisions[0].prints

    assert (recorded.attempt_id, recorded.finished_at, recorded.copies_good) == (None, None, None)


def test_a_report_about_an_unknown_revision_is_not_found(session: Session) -> None:
    attempt_id = uuid4()
    fact = PrintFact(attempt_id, uuid4(), PrintOutcome.SUCCESS, 1, None, None, finished_at=None)

    with pytest.raises(NotFoundError):
        library.record_prints(session, attempt_id, [fact])
