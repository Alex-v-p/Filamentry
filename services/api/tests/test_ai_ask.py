"""The owner's questions, answered with and without AI."""

from dataclasses import replace
from decimal import Decimal
from typing import Any, get_args
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.activity.models import ActivityRecord
from filamentry.ai import ask, proposals, runs, service, spool_fit, suggestions, tools
from filamentry.ai.answers import PlateFilter
from filamentry.ai.contracts import (
    AiState,
    Feature,
    ProposalKind,
    ProposalStatus,
    RunStatus,
)
from filamentry.ai.providers import base, fake
from filamentry.core.database import unit_of_work
from filamentry.core.errors import NotFoundError, TooManyRequestsError
from filamentry.core.jobs import Lane
from tests.test_ai_fakes import (
    FakeLibrary,
    FakePrinter,
    install_stock,
    plate,
    run_jobs,
    spool,
    use_fake_ai,
)

pytestmark = pytest.mark.postgres


@pytest.fixture
def catalogue(monkeypatch: pytest.MonkeyPatch) -> FakeLibrary:
    library = FakeLibrary()
    library.install(monkeypatch)
    FakePrinter().install(monkeypatch)
    install_stock(
        monkeypatch,
        [plate("Clip", "21.54"), plate("Hood", "135.23"), plate("Unsliced", None)],
        [spool("Black A", "100"), spool("Black Z", None)],
    )
    use_fake_ai(monkeypatch)

    return library


def _ask(
    factory: sessionmaker[Session], question: str, model_id: UUID | None = None
) -> ask.AskResult:
    with unit_of_work(factory) as session:
        queued = ask.ask(session, question, model_id)

    run_jobs(factory, Lane.ASK)

    with unit_of_work(factory) as session:
        return ask.result_of(session, queued.run_id) if queued.run_id else queued


def test_the_split_sleeve_is_found_with_the_revision_that_fit(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    result = _ask(
        session_factory,
        "Find the split thing I used for a network cable through a 25 mm wall hole.",
    )
    answer = result.answer

    assert result.status is RunStatus.SUCCEEDED
    assert answer.sample and answer.intent == "search_library"
    assert answer.models[0].model_id == catalogue.by_key["sleeve"]
    assert [ref.label for ref in answer.models[0].best_revisions] == ["b"]
    assert answer.library_filter and answer.library_filter.text


def test_small_black_petg_parts_list_unestimated_plates_apart(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    answer = _ask(
        session_factory, "Show small parts I can print with less than 50 g of black PETG."
    ).answer

    assert [item.name for item in answer.plates] == ["Clip"]
    assert str(answer.plates[0].reserve_g) == "27"
    assert [item.name for item in answer.plates_missing_estimate] == ["Unsliced"]
    assert answer.plate_filter and answer.plate_filter.max_grams == 50


def test_which_version_fit_compares_revisions_without_mentioning_parts(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    answer = _ask(session_factory, "Which version fit, and what did I change?").answer
    (sleeve,) = answer.comparisons

    assert sleeve.part_name is None
    assert [(item.label, item.fit) for item in sleeve.revisions] == [
        ("a", "poor_fit"),
        ("b", "fit_confirmed"),
    ]
    assert "Note: Shorter collar" in sleeve.revisions[1].changes


def test_a_job_that_does_not_fit_names_the_plate_and_the_shortfall(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    answer = _ask(
        session_factory,
        "Why can't I fit this job on my remaining rolls?",
        catalogue.by_key["rail"],
    ).answer
    (shortfall,) = answer.shortfalls

    assert shortfall.plate_name == "Hood"
    assert shortfall.needed_g == 150 and shortfall.shortfall_g == 50
    assert any("Black Z" in gap for gap in answer.gaps)


def test_tag_requests_wait_for_confirmation_and_print_questions_admit_ignorance(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    tags = _ask(session_factory, "Suggest tags for these new files.").answer
    status = _ask(session_factory, "Is something wrong with this print?").answer

    assert tags.needs_confirmation and tags.suggest_for and not catalogue.suggestions
    (check,) = status.print_checks
    assert check.detector == "not_checked" and check.frame_at is None


def test_no_tool_can_touch_a_printer_or_change_anything() -> None:
    reading = {name for name, tool in tools.TOOLS.items() if tool.access is tools.Access.READ}

    assert set(tools.TOOLS) - reading == {"suggest_tags"}
    assert set(tools.TOOLS) == set(get_args(ask.AskReply.model_fields["intent"].annotation))


def test_with_ai_off_a_question_is_a_plain_search(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    FakeLibrary().install(monkeypatch)

    result = _ask(session_factory, "muurdoorvoer")

    assert result.run_id is None
    assert result.answer.mode == "plain_search" and result.answer.notice
    assert result.answer.models[0].name == "Split Ethernet sleeve"


def test_an_unreachable_ai_gives_plain_search_and_is_not_reported_as_off(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    asleep = base.HealthReport(AiState.UNREACHABLE, "It may be asleep.")
    monkeypatch.setattr(fake.FakeProvider, "health", lambda self: asleep)

    result = _ask(session_factory, "muurdoorvoer")

    assert result.run_id is None
    assert "not reachable" in (result.answer.notice or "")

    with unit_of_work(session_factory) as session:
        assert service.status(session).state is AiState.UNREACHABLE


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (base.InvalidReply("bad"), RunStatus.FAILED),
        (base.TimedOut("slow"), RunStatus.TIMED_OUT),
    ],
)
def test_a_failed_run_stays_inspectable_and_can_be_retried(
    session_factory: sessionmaker[Session],
    catalogue: FakeLibrary,
    monkeypatch: pytest.MonkeyPatch,
    failure: base.AiError,
    status: RunStatus,
) -> None:
    def fail(self: fake.FakeProvider, request: base.ChatRequest, **kwargs: Any) -> str:
        raise failure

    with monkeypatch.context() as broken:
        broken.setattr(fake.FakeProvider, "chat", fail)
        result = _ask(session_factory, "muurdoorvoer")

    assert result.status is status
    assert result.run_id
    assert result.answer.mode == "plain_search"

    with unit_of_work(session_factory) as session:
        retried = runs.retry(session, OWNER, result.run_id)

    run_jobs(session_factory, Lane.ASK)

    with unit_of_work(session_factory) as session:
        assert runs.get(session, retried.id).status == RunStatus.SUCCEEDED
        assert runs.get(session, result.run_id).error


def test_a_reply_after_cancel_is_thrown_away(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    with unit_of_work(session_factory) as session:
        run_id = ask.ask(session, "muurdoorvoer", None).run_id

    assert run_id

    original = fake.FakeProvider.chat

    def cancel_while_thinking(
        self: fake.FakeProvider, request: base.ChatRequest, **kwargs: Any
    ) -> str:
        with unit_of_work(session_factory) as session:
            runs.cancel(session, OWNER, run_id)

        return original(self, request, timeout_s=1, checkpoint=lambda: None)

    monkeypatch.setattr(fake.FakeProvider, "chat", cancel_while_thinking)
    run_jobs(session_factory, Lane.ASK)

    with unit_of_work(session_factory) as session:
        run = runs.get(session, run_id)
        assert run.status == RunStatus.CANCELLED and run.result is None


def test_a_full_background_queue_does_not_stop_a_question(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    with unit_of_work(session_factory) as session:
        controls = service.controls(session)
        controls.queue_limit = 1

    with unit_of_work(session_factory) as session:
        suggestions.request_suggestions(session, catalogue.by_key["sleeve"], Feature.TAGS)

        assert ask.ask(session, "muurdoorvoer", None).run_id
        assert service.status(session).queued == {"ask": 1, "background": 1, "detection": 0}

        with pytest.raises(TooManyRequestsError):
            suggestions.request_suggestions(session, catalogue.by_key["rail"], Feature.TAGS)


def test_a_plate_holding_an_older_version_is_named_instead_of_checked() -> None:
    outdated = replace(plate("Old hood", "500"), holds_older_version=True)

    shortfalls, gaps = spool_fit.check([outdated], [spool("Black A", "100")])

    assert shortfalls == [] and any("Old hood" in gap for gap in gaps)


def test_plates_that_fit_when_divided_well_are_not_reported_short() -> None:
    # With the margin: 40, 30, 30 and 30 g on spools of 70 and 60 g.
    plates = [plate(name, grams) for name, grams in [("A", "34.25"), ("B", "25"), ("C", "25")]]
    plates.append(plate("D", "25"))
    stock = [spool("Black A", "70"), spool("Black B", "60")]

    reserved = [spool_fit.with_margin(item.total_grams) for item in plates if item.total_grams]
    assert reserved == [40, 30, 30, 30]
    assert spool_fit.check(plates, stock) == ([], [])


def test_the_shortfall_of_competing_plates_is_the_minimum() -> None:
    plates = [plate("A", "34.25"), plate("B", "25"), plate("C", "25"), plate("D", "25.9")]

    shortfalls, gaps = spool_fit.check(plates, [spool("Black A", "70"), spool("Black B", "60")])

    assert [(int(item.shortfall_g), item.after_other_plates) for item in shortfalls] == [(1, True)]
    assert gaps == []


def test_a_search_that_gives_up_says_so_and_still_names_certain_shortfalls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(spool_fit, "SEARCH_LIMIT", 1)
    plates = [plate("Huge", "200"), plate("A", "34.25"), plate("B", "25"), plate("C", "25")]

    shortfalls, gaps = spool_fit.check(plates, [spool("Black A", "70"), spool("Black B", "30")])

    assert [item.plate_name for item in shortfalls] == ["Huge"]
    assert any("could not be determined" in gap for gap in gaps)


def test_a_question_about_an_unknown_model_is_refused_or_fails_cleanly(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    with pytest.raises(NotFoundError), unit_of_work(session_factory) as session:
        ask.ask(session, "Why does it not fit?", uuid4())

    rail = catalogue.by_key["rail"]

    with unit_of_work(session_factory) as session:
        run_id = ask.ask(session, "Why does it not fit?", rail).run_id

    del catalogue.models[rail]
    run_jobs(session_factory, Lane.ASK)

    assert run_id

    with unit_of_work(session_factory) as session:
        result = ask.result_of(session, run_id)

    assert result.status is RunStatus.FAILED and result.answer.mode == "plain_search"


def test_only_the_newest_filter_waits_and_can_be_accepted_as_edited(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    _ask(session_factory, "muurdoorvoer")
    _ask(session_factory, "Show small parts I can print with less than 50 g of black PETG.")

    with unit_of_work(session_factory) as session:
        (waiting,), _ = proposals.list_proposals(
            session,
            status=ProposalStatus.PENDING,
            kind=ProposalKind.SEARCH_FILTER,
            model_id=None,
            limit=10,
            offset=0,
        )
        accepted = proposals.decide(
            session, OWNER, waiting.id, accept=True, value=PlateFilter(max_grams=Decimal(30))
        )

        assert accepted.accepted_value == {"filter": {"max_grams": "30"}}
        event = session.execute(
            select(ActivityRecord).where(ActivityRecord.action == "ai.proposal_accepted")
        ).scalar_one()
        assert "PETG" not in event.summary and "30" not in event.summary


def test_a_comparison_names_the_part_a_gap_is_about(
    session_factory: sessionmaker[Session], catalogue: FakeLibrary
) -> None:
    sleeve = catalogue.by_key["sleeve"]
    context = catalogue.models[sleeve]
    (body,) = context.parts
    lid = replace(body, part_id=uuid4(), name="Lid", revisions=body.revisions[-1:])
    body = replace(body, name="Body", revisions=body.revisions[:1] * 2)
    catalogue.models[sleeve] = replace(context, parts=(body, lid))

    answer = _ask(session_factory, "Which version fit, and what did I change?", sleeve).answer

    assert any("Body" in gap and "confirmed fit" in gap for gap in answer.gaps)
    assert any("Lid" in gap and "only one version" in gap for gap in answer.gaps)
