"""Tag decisions, fit verdicts and print reports: repeats change nothing."""

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER, Actor, ActorType
from filamentry.activity.models import ActivityRecord
from filamentry.core.errors import NotFoundError
from filamentry.library import service as library
from filamentry.library.contracts import (
    FitNote,
    FitResult,
    ImportedPrint,
    NewModel,
    NewRevision,
    PrintFact,
    PrintOutcome,
    SuggestionOrigin,
    TagSuggestion,
)
from filamentry.library.views import model_detail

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


def test_proposals_never_change_the_owners_own_tags(session: Session, model_id: UUID) -> None:
    library.set_tag_lock(session, OWNER, model_id, "petg", True)
    proposal_id = suggest(session, model_id, "PETG")
    library.decide_tag(session, OWNER, proposal_id, accept=False)

    assert tags(session, model_id) == {"PETG": ("locked", None)}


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
