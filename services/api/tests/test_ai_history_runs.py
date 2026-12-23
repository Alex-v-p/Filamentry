"""The history of runs, texts, filters, settings and trials of the AI module."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    OWNER,
    ActivityFilter,
    ActivityOutcome,
    ActivityTopic,
    ActorType,
    UndoAvailability,
)
from filamentry.ai import ask, history_text, proposals, runs, service, suggestions, trials
from filamentry.ai.contracts import Feature, ProposalKind, Sensitivity
from filamentry.ai.detection_rules import TrialFigures
from filamentry.ai.providers import fake
from filamentry.ai.providers.base import TimedOut, Unreachable
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from filamentry.core.settings import get_settings
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_ai_fakes import run_jobs, use_fake_ai
from tests.test_ai_history_support import (
    actions_of,
    clip,
    entries_of,
    proposal_of,
    suggest,
)
from tests.test_library_history_models import save

pytestmark = pytest.mark.postgres
__all__ = ["clip"]


def _all_actions(session: Session) -> list[str]:
    entries, _ = activity.list_events(session, ActivityFilter(), limit=100)

    return [entry.action for entry in reversed(entries)]


# --- Runs ---------------------------------------------------------------------------------------


def test_a_question_is_one_entry_that_never_holds_its_words(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake_ai(monkeypatch)

    with unit_of_work(session_factory) as session:
        run_id = ask.ask(session, "Where is my secret bracket?", None).run_id

    run_jobs(session_factory, Lane.ASK)
    assert run_id is not None

    with session_factory() as session:
        entry = the_entry(session, "ai.run_requested")
        check_entry(entry, reads="Asked AI a question", linked={run_id})
        assert _all_actions(session) == ["ai.run_requested"]
        assert "bracket" not in repr(entry)


def test_a_failed_run_says_why_and_trying_again_starts_a_new_group(
    session_factory: sessionmaker[Session], clip: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    def asleep(*args: Any, **kwargs: Any) -> str:
        raise Unreachable("The AI server is not reachable. It may be asleep.")

    with monkeypatch.context() as patch:
        patch.setattr(fake.FakeProvider, "chat", asleep)
        suggest(session_factory, clip)

    with session_factory() as session:
        failed = the_entry(session, "ai.run_failed")
        under = "Suggest tags. The AI server is not reachable. It may be asleep."
        assert (failed.actor_type, failed.outcome) == (ActorType.APP, ActivityOutcome.FAILED)
        check_entry(
            failed,
            reads="Couldn't finish an AI task",
            under=under,
            linked={clip},
            own={clip: ("Filamentry couldn't finish an AI task", under)},
        )
        assert failed.target_id is not None
        failed_run_id = failed.target_id

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            again = runs.retry(session, OWNER, failed_run_id).id

    with session_factory() as session:
        retried = the_entry(session, "ai.run_retried")
        check_entry(
            retried,
            reads="Tried an AI task again",
            under="Suggest tags.",
            linked={clip, again},
            own={clip: ("You tried an AI task again", "Suggest tags.")},
        )
        assert retried.correlation_id != failed.correlation_id
        assert actions_of(session, clip).count("ai.run_requested") == 1


def test_asking_again_while_a_run_waits_and_cancelling_twice_add_nothing(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    with unit_of_work(session_factory) as session:
        for _ in range(2):
            run_id = suggestions.request_suggestions(session, clip, Feature.TAGS).id

        for _ in range(2):
            runs.cancel(session, OWNER, run_id)

    with session_factory() as session:
        assert actions_of(session, clip)[1:] == ["ai.run_requested", "ai.run_cancelled"]
        cancelled = the_entry(session, "ai.run_cancelled")
        assert cancelled.outcome is ActivityOutcome.CANCELLED
        assert cancelled.actor_type is ActorType.OWNER


def test_a_run_dropped_because_ai_was_turned_off_is_cancelled_by_filamentry(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    with unit_of_work(session_factory) as session:
        suggestions.request_suggestions(session, clip, Feature.TAGS)
        service.controls(session).tags_enabled = False

    run_jobs(session_factory, Lane.BACKGROUND)

    with session_factory() as session:
        cancelled = the_entry(session, "ai.run_cancelled")
        assert cancelled.actor_type is ActorType.APP
        assert written_out(cancelled.detail) == "Suggest tags. This AI feature is switched off."


# --- Descriptions and filters -------------------------------------------------------------------


def test_an_accepted_description_can_be_undone_until_it_changes(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    suggest(session_factory, clip, Feature.SUMMARIES)
    proposal_id = proposal_of(session_factory, clip, ProposalKind.DESCRIPTION)

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            proposals.decide(session, OWNER, proposal_id, accept=True)

    with unit_of_work(session_factory) as session:
        # The summary beside it came from the same run, so it is in the same entry.
        suggested = the_entry(session, "ai.proposal_proposed")
        assert written_out(suggested.sentence) == "Suggested a description"

        accepted = the_entry(session, "ai.proposal_accepted")
        under = "Suggested by AI, accepted by you."
        check_entry(
            accepted,
            reads="Accepted the description",
            under=under,
            linked={clip},
            own={clip: ("You accepted the description", under)},
        )
        assert accepted.changes["description"]["from"] is None
        assert accepted.undo.availability is UndoAvailability.POSSIBLE

        save(session, clip, description="My own words")

        accepted = the_entry(session, "ai.proposal_accepted")
        assert accepted.undo.by_event_id == entries_of(session, clip)[0].id


def test_a_description_the_owner_typed_himself_already_gives_no_second_entry(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    suggest(session_factory, clip, Feature.SUMMARIES)
    proposal_id = proposal_of(session_factory, clip, ProposalKind.DESCRIPTION)

    with unit_of_work(session_factory) as session:
        save(session, clip, description=proposals.get(session, proposal_id).value["text"])
        typed = entries_of(session, clip)[0]
        proposals.decide(session, OWNER, proposal_id, accept=True)

        assert entries_of(session, clip)[0].id == typed.id


def test_a_rejected_description_is_one_entry(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    suggest(session_factory, clip, Feature.SUMMARIES)
    proposal_id = proposal_of(session_factory, clip, ProposalKind.DESCRIPTION)

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            proposals.decide(session, OWNER, proposal_id, accept=False)

    with session_factory() as session:
        entry = the_entry(session, "ai.proposal_rejected")
        assert written_out(entry.sentence) == "Rejected the description"
        assert entry.outcome is ActivityOutcome.REJECTED


def test_filters_from_a_question_never_show_the_owners_words(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake_ai(monkeypatch)

    with unit_of_work(session_factory) as session:
        ask.ask(session, "secret bracket", None)

    run_jobs(session_factory, Lane.ASK)

    with unit_of_work(session_factory) as session:
        (waiting,), _ = proposals.list_proposals(
            session,
            status=None,
            kind=ProposalKind.SEARCH_FILTER,
            model_id=None,
            limit=10,
            offset=0,
        )
        proposals.decide(session, OWNER, waiting.id, accept=False)

        entry = the_entry(session, "ai.proposal_rejected")
        # An entry of its own, never a step of the question.
        assert entry.correlation_id != the_entry(session, "ai.run_requested").correlation_id
        assert written_out(entry.sentence) == "Turned down the proposal **Filters from a question**"
        assert "bracket" not in repr(entry)


# --- Settings -----------------------------------------------------------------------------------


def test_a_switch_and_several_settings_say_what_they_were(session: Session) -> None:
    for _ in range(2):
        service.change_controls(session, OWNER, 1, {"auto_accept_tags": True})

    service.change_controls(
        session, OWNER, 2, {"queue_limit": 60, "background_expiry_s": 5400, "auto_generate": True}
    )
    service.change_controls(session, OWNER, 3, {"auto_accept_tags": False})

    entries, _ = activity.list_events(session, ActivityFilter(), limit=10)
    off, several, on = entries
    check_entry(on, reads='Turned "Accept AI tags by themselves" on', under="Off to on.")
    check_entry(
        several,
        reads="Changed 3 settings",
        under=(
            "Waiting jobs 50 to 60. Drop after 24 h to 90 min. "
            "Suggest tags for new models off to on."
        ),
    )
    check_entry(
        off,
        reads='Turned "Accept AI tags by themselves" off',
        under="On to off. Tags that were added before stay.",
    )
    assert off.topic is ActivityTopic.SETTINGS
    assert several.undo.availability is UndoAvailability.POSSIBLE
    assert on.undo.by_event_id == off.id


def test_every_setting_has_a_name() -> None:
    assert set(history_text.SETTINGS) == set(service.DEFAULT_CONTROLS)


# --- Trials -------------------------------------------------------------------------------------


@pytest.fixture
def trial_id(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> UUID:
    use_fake_ai(monkeypatch)
    monkeypatch.setenv("FILAMENTRY_CACHE_DIR", str(tmp_path))
    get_settings.cache_clear()

    with unit_of_work(session_factory) as session:
        trial = trials.create(session, "Synthetic", 30, Sensitivity.NORMAL, 30)

        for offset_s in (0, 30, 60):
            trials.add_frame(session, trial.id, offset_s, None, b"<svg></svg>")

        return trial.id


def test_a_trial_is_written_down_when_it_starts_ends_and_goes(
    session_factory: sessionmaker[Session], trial_id: UUID
) -> None:
    for _ in range(2):
        with unit_of_work(session_factory) as session:
            trials.start(session, OWNER, trial_id)

    run_jobs(session_factory, Lane.BACKGROUND)

    with unit_of_work(session_factory) as session:
        trials.delete(session, OWNER, trial_id)

    with session_factory() as session:
        entries = list(reversed(entries_of(session, trial_id)))
        assert [written_out(entry.sentence) for entry in entries] == [
            "Started a trial with 3 pictures",
            "Finished the trial",
            "Deleted a trial",
        ]
        assert {entry.topic for entry in entries} == {ActivityTopic.ALERTS}
        assert entries[1].actor_type is ActorType.APP
        assert written_out(entries[1].detail) == (
            "No failure in these pictures. False alarms in 2 min: 0."
        )


def test_a_trial_that_gives_up_says_why_once(
    session_factory: sessionmaker[Session], trial_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow(*args: Any, **kwargs: Any) -> str:
        raise TimedOut("The AI took too long to answer.")

    monkeypatch.setattr(fake.FakeProvider, "chat", slow)
    monkeypatch.setattr(trials, "MAX_ATTEMPTS", 1)

    with unit_of_work(session_factory) as session:
        trials.start(session, OWNER, trial_id)

    run_jobs(session_factory, Lane.BACKGROUND)

    with session_factory() as session:
        entry = the_entry(session, "detection.trial_failed")
        check_entry(
            entry,
            reads="Couldn't finish the trial",
            under="The AI took too long to answer.",
            linked={trial_id},
        )
        assert entry.outcome is ActivityOutcome.FAILED


def test_the_result_of_a_trial_never_turns_unknown_into_zero() -> None:
    nothing_fine = TrialFigures(4, 1, 0, 0, None, 3, 1, 30, 2)
    words = history_text.trial_finished(nothing_fine)

    assert words.detail == (
        "Failures found: 2 of 3. No pictures without a failure. Not checked: 2 pictures."
    )


def test_a_run_about_a_model_that_is_gone_is_still_written_down(
    session_factory: sessionmaker[Session], clip: UUID
) -> None:
    with unit_of_work(session_factory) as session:
        run = suggestions.request_suggestions(session, clip, Feature.TAGS)
        gone = uuid4()
        run.model_id = gone
        run.request = {"model_id": str(gone)}
        runs.cancel(session, OWNER, run.id)

        entry = the_entry(session, "ai.run_cancelled")
        assert gone in {item.id for item in entry.items}
