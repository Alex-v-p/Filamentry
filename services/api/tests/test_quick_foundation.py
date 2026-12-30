"""Contract examples shared by the quick flows. All identifiers are synthetic."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.errors import ConflictError, FieldProblem, Issue, Problem
from filamentry.core.idempotency import KEY_REUSED, fingerprint, run_once
from filamentry.core.quick_contracts import QuickResult, ResultPatch, UndoRef, warning_issue


def test_only_partial_requests_distinguish_omission_from_clear_and_zero() -> None:
    lines: tuple[dict[str, str | None], ...] = ({}, {"grams": None}, {"grams": "0"})
    blank, cleared, zero = [ResultPatch.model_validate({"lines": [line]}) for line in lines]

    assert fingerprint(blank) == fingerprint(cleared)
    assert len({fingerprint(item, partial=True) for item in (blank, cleared, zero)}) == 3
    assert fingerprint(blank, partial=True) == fingerprint({"lines": [{}]})
    assert ResultPatch.model_validate({"lines": [{"grams": "12.345"}]}).model_dump(
        mode="json", exclude_unset=True
    ) == {"lines": [{"grams": "12.345"}]}


def test_issues_keep_legacy_errors_context_and_detail() -> None:
    issue = Issue(code="weight", field="lines.2.grams", row_id="blue", message="Enter grams.")
    problem = Problem(
        status=422,
        title="Check this",
        detail="Check the weight.",
        code="invalid_input",
        context={"issues": [issue.model_dump()], "other": 1},
    )
    assert problem.errors == [FieldProblem(field="lines.2.grams", message=issue.message)]
    assert problem.context["other"] == 1
    assert problem.detail == "Check the weight."
    old = Problem.model_validate({**problem.model_dump(), "context": {}})
    assert old.context["issues"][0]["message"] == issue.message


def test_override_is_only_for_this_warning_target_values_and_current_evidence() -> None:
    request = ResultPatch(basis="seen", version=1)
    warning = Issue(code="over", kind="warning", message="Only 65 g was left.")

    def check(body: ResultPatch, scope: str = "print:a", current: str = "v1") -> Issue | None:
        return warning_issue(warning, request=body, scope=scope, current_basis=current)

    asked = check(request)
    assert asked and asked.token
    approved = request.model_copy(update={"override_tokens": [asked.token]})
    assert check(approved) is None
    assert check(approved, current="v2")
    assert check(approved, scope="print:b")
    assert check(approved.model_copy(update={"lines": None}))
    assert check(approved.model_copy(update={"version": 2}))
    with pytest.raises(ValueError):
        warning_issue(
            Issue(code="conflict", message="Review changes."),
            request=approved,
            scope="print:a",
            current_basis="v1",
        )


@pytest.mark.postgres
def test_parallel_patch_replays_and_changed_body_is_refused(
    session_factory: sessionmaker[Session],
) -> None:
    key = str(uuid4())
    ready = Barrier(2)
    calls: list[int] = []

    def store() -> QuickResult:
        calls.append(1)
        return QuickResult(event_id=uuid4(), undo=UndoRef(kind="printer", id=uuid4()))

    def send(body: ResultPatch) -> QuickResult:
        with session_factory.begin() as session:
            return run_once(
                session,
                key=key,
                scope="print:test",
                request=body,
                partial=True,
                result_type=QuickResult,
                operation=store,
            )

    def together() -> QuickResult:
        ready.wait(timeout=10)
        return send(ResultPatch())

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = [pool.submit(together) for _ in range(2)]
        assert first.result() == second.result() == send(ResultPatch())

    with pytest.raises(ConflictError) as refusal:
        send(ResultPatch(lines=None))
    assert refusal.value.code == KEY_REUSED
    assert calls == [1]


@pytest.mark.postgres
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "planner/queue"),
        ("POST", "planner/queue"),
        ("PATCH", "planner/queue/{id}"),
        ("GET", "planner/queue/forecast"),
        ("POST", "planner/runs/{id}/record"),
        ("GET", "filament/slot-reviews"),
        ("POST", "filament/slot-reviews/{id}/answer"),
        ("POST", "filament/weigh-ins/{id}/apply"),
        ("GET", "imports/drops/{id}"),
        ("POST", "imports/drops/{id}/finish"),
        ("POST", "imports/drops/{id}/undo"),
    ],
)
def test_quick_routes_reach_real_reads_or_require_a_valid_write(
    client: TestClient, method: str, path: str
) -> None:
    url = "/api/v1/" + path.format(id=uuid4())
    response = client.request(method, url, headers={"Idempotency-Key": str(uuid4())})
    if method != "GET":
        assert response.status_code == 422, response.text
        assert response.json()["detail"]
    elif path.startswith("imports/drops"):
        assert response.status_code == 404, response.text
    else:
        assert response.status_code == 200, response.text
        assert isinstance(response.json(), dict if path.endswith("forecast") else list)


def test_upgrade_settlement_markers_are_sql_literals(monkeypatch: pytest.MonkeyPatch) -> None:
    from pathlib import Path
    from runpy import run_path

    from alembic import op
    from sqlalchemy import text

    statements: list[str] = []
    migration = run_path(
        str(next((Path(__file__).parents[1] / "migrations" / "versions").glob("0014_*.py")))
    )
    monkeypatch.setattr(op, "execute", statements.append)
    for name in ("alter_column", "drop_index", "create_index"):
        monkeypatch.setattr(op, name, lambda *args, **kwargs: None)
    migration["upgrade"]()
    migration["downgrade"]()
    changes = [s for s in statements if "before_quick" in s]
    assert len(changes) == 2
    assert all(not text(s).compile().params for s in changes)


def test_previous_log_payload_retains_nested_defaults_only_for_legacy_requests() -> None:
    from filamentry.printer.schemas import LogAttemptRequest

    line = {"spool_id": str(uuid4()), "grams": "24"}
    body = {"name": "Clip", "result": "good", "lines": [line]}
    request = LogAttemptRequest.model_validate(body)
    expected = {
        **body,
        "lines": [
            {
                **line,
                "channel": None,
                "provenance": "manual",
                "after_weigh_in_g": None,
                "part_after_unknown": False,
            }
        ],
        "contents": [],
        "notes": None,
        "photo": None,
        "status": None,
        "plate_id": None,
        "revision_id": None,
        "copies": 1,
        "printer_id": None,
        "started_at": None,
        "ended_at": None,
        "planned_run_id": None,
        "imported": False,
        "history_grams": None,
    }
    assert request.before_quick() == expected
    for extra in (
        {"outside_plan": False},
        {"contents": None},
        {"lines": [{**line, "line_id": None}]},
        {"basis": None},
    ):
        assert LogAttemptRequest.model_validate({**body, **extra}).before_quick() is None


def test_a_named_quick_result_cannot_record_a_removed_run(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    from filamentry.core.errors import InvalidInputError
    from filamentry.printer import requests
    from filamentry.printer.schemas import LogAttemptRequest

    planner = Mock()
    planner.plate_for_run.return_value = None
    monkeypatch.setattr(requests, "plan", lambda: planner)
    run = uuid4()
    with Session() as session:
        legacy = LogAttemptRequest(status="finished", name="Clip", planned_run_id=run)
        assert requests.new_attempt_of(session, legacy).planned_run_id == run
        for action in ({"result": "good"}, {"status": "started"}):
            request = LogAttemptRequest.model_validate(
                {"planned_run_id": run, "name": "Clip", **action}
            )
            with pytest.raises(InvalidInputError, match="no longer in the queue"):
                requests.new_attempt_of(session, request)


def test_current_figure_cannot_be_claimed_twice_on_an_older_print(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decimal import Decimal
    from unittest.mock import Mock

    from filamentry.core.errors import InvalidInputError
    from filamentry.core.signals import Provenance
    from filamentry.imports.contracts import ChannelRequirement
    from filamentry.printer import line_origins
    from filamentry.printer.models import Attempt
    from filamentry.spools.contracts import UsageLine

    attempt = Attempt(plate_id=uuid4(), usage_lines=[], start_estimates=None)
    plate = Mock(
        estimate_provenance=Provenance.SLICER,
        channels=[
            ChannelRequirement(1, "PLA", "Black", None, Decimal(24)),
            ChannelRequirement(2, "PLA", "White", None, Decimal(6)),
        ],
    )
    monkeypatch.setattr(line_origins, "known_plate", lambda session, plate_id: plate)
    first = UsageLine(uuid4(), 1, Decimal(24), Provenance.SLICER)
    second = UsageLine(uuid4(), 2, Decimal(24), Provenance.SLICER)
    with Session() as session:
        line_origins.check(session, attempt, (first,))
        with pytest.raises(InvalidInputError, match="Estimate already used"):
            line_origins.check(session, attempt, (first, second))


def test_printing_copy_uses_its_start_figure_outside_the_solver() -> None:
    from decimal import Decimal
    from unittest.mock import Mock

    from filamentry.planner.problem.book import Stage
    from filamentry.planner.routes_forecast import _figures

    run = Mock(run_id=uuid4(), plate_id=uuid4(), stage=Stage.PRINTING, is_open=False)
    run.attempt.start_grams = Decimal(24)
    plate = Mock(
        duration_s=1200, total_grams=Decimal(30), estimate_stale=False, holds_older_version=False
    )
    question = Mock(figures={})
    question.book.plates = {run.plate_id: plate}
    assert _figures(question, run) == (1200, Decimal(24))
    plate.estimate_stale = True
    assert _figures(question, run) == (None, Decimal(24))
