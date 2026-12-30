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
