"""Status, switches, runs and questions."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.ai import ask, runs, service, suggestions
from filamentry.ai.answers import Answer
from filamentry.ai.contracts import Feature, RunStatus
from filamentry.ai.schemas import (
    AskRequest,
    ControlsOut,
    ControlsUpdate,
    FiltersRequest,
    RunList,
    RunOut,
    StatusOut,
    SuggestRequest,
)
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep, unit_of_work
from filamentry.core.errors import InvalidInputError
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.pagination import Limit, Offset, Page

router = APIRouter()


@router.get("/status")
def get_status(session: SessionDep) -> StatusOut:
    return StatusOut.model_validate(service.status(session))


@router.post("/status/check")
def check_status() -> StatusOut:
    """Tries the AI now, including one small test reply."""
    state, detail, capabilities = service.check_health(test_reply=True)

    with unit_of_work() as session:
        service.store_health(session, state, detail, capabilities)
        return StatusOut.model_validate(service.status(session))


@router.get("/controls")
def get_controls(session: SessionDep) -> ControlsOut:
    return ControlsOut.model_validate(service.controls(session))


@router.put("/controls")
def update_controls(
    body: ControlsUpdate, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> ControlsOut:
    def change() -> ControlsOut:
        values = body.model_dump(exclude={"version"})
        row = service.change_controls(session, actor, body.version, values)

        return ControlsOut.model_validate(row)

    return run_once(
        session,
        scope="ai.controls",
        key=key,
        request=body,
        result_type=ControlsOut,
        operation=change,
    )


@router.get("/runs")
def list_runs(
    session: SessionDep,
    status: RunStatus | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[RunOut]:
    rows, total = runs.list_runs(session, status=status, limit=limit, offset=offset)
    items = [RunOut.model_validate(row) for row in rows]

    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/runs/{run_id}")
def get_run(run_id: UUID, session: SessionDep) -> RunOut:
    return RunOut.model_validate(runs.get(session, run_id))


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey) -> RunOut:
    return run_once(
        session,
        scope=f"ai.cancel:{run_id}",
        key=key,
        request={},
        result_type=RunOut,
        operation=lambda: RunOut.model_validate(runs.cancel(session, actor, run_id)),
    )


@router.post("/runs/{run_id}/retry")
def retry_run(run_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey) -> RunOut:
    return run_once(
        session,
        scope=f"ai.retry:{run_id}",
        key=key,
        request={},
        result_type=RunOut,
        operation=lambda: RunOut.model_validate(runs.retry(session, actor, run_id)),
    )


@router.post("/ask")
def ask_question(
    body: AskRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> ask.AskResult:
    return run_once(
        session,
        scope="ai.ask",
        key=key,
        request=body,
        result_type=ask.AskResult,
        operation=lambda: ask.ask(session, body.question, body.model_id, actor=actor),
    )


@router.get("/ask/{run_id}")
def get_answer(run_id: UUID, session: SessionDep) -> ask.AskResult:
    return ask.result_of(session, run_id)


@router.post("/ask/filters")
def apply_filters(body: FiltersRequest, session: SessionDep) -> Answer:
    """Runs filters the owner edited. Works without AI."""
    return ask.answer_filters(session, body.library_filter, body.plate_filter)


@router.post("/suggestions")
def request_suggestions(
    body: SuggestRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> RunList:
    allowed = (Feature.TAGS, Feature.SUMMARIES)

    if any(feature not in allowed for feature in body.features):
        raise InvalidInputError("Suggestions are for tags and summaries.")

    def queue() -> RunList:
        queued = [
            suggestions.request_suggestions(session, model_id, feature, actor=actor)
            for model_id in body.model_ids
            for feature in body.features
        ]

        return RunList(runs=[RunOut.model_validate(run) for run in queued])

    return run_once(
        session, scope="ai.suggest", key=key, request=body, result_type=RunList, operation=queue
    )
