"""Status, switches and runs."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.ai import node_test, run_details, runs, sample_scope, service
from filamentry.ai.contracts import RunStatus
from filamentry.ai.providers import is_node_set_up
from filamentry.ai.schemas import (
    AiSettingsPage,
    AiSettingsSaved,
    AiSettingsUpdate,
    ConnectionTest,
    ControlsOut,
    ControlsUpdate,
    LatestRuns,
    RunDetails,
    RunOut,
    RunRow,
    RunsPutBack,
    RunsPutBackRequest,
    StatusOut,
)
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep, unit_of_work
from filamentry.core.errors import InvalidInputError
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.pagination import Limit, Offset, Page

router = APIRouter()


@router.get("/settings")
def get_ai_settings(session: SessionDep) -> AiSettingsPage:
    return run_details.settings_page(session)


@router.put("/settings")
def update_ai_settings(
    body: AiSettingsUpdate, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> AiSettingsSaved:
    def save() -> AiSettingsSaved:
        row = service.controls(session, lock=True)

        if body.background_expiry_s < 3600 and body.background_expiry_s != row.background_expiry_s:
            raise InvalidInputError("Enter a drop time of at least one hour.")

        values = {
            column: getattr(body, name) for name, column in run_details.SETTING_COLUMNS.items()
        }
        if not body.ai_on and not (is_node_set_up() or sample_scope.is_on(session, row)):
            # A switch save echoes the effective value when no AI is set up.
            values["enabled"] = row.enabled

        saved = runs.save_settings(session, actor, body.version, values)

        return AiSettingsSaved(
            settings=run_details.settings_page(session),
            cancelled_runs=len(saved.cancelled),
            cancelled_run_ids=saved.cancelled,
            event_id=saved.event_id,
        )

    return run_once(
        session,
        scope="ai.settings",
        key=key,
        request=body,
        result_type=AiSettingsSaved,
        operation=save,
    )


@router.post("/test")
def test_connection(session: SessionDep, actor: OwnerDep, key: IdempotencyKey) -> ConnectionTest:
    """Four steps, at most 30 seconds together. Takes no turn (``turns``)."""
    return run_once(
        session,
        scope="ai.test",
        key=key,
        request={},
        result_type=ConnectionTest,
        operation=lambda: node_test.test_connection(session),
    )


@router.get("/latest-runs")
def get_latest_runs(session: SessionDep, all_waiting: bool = False) -> LatestRuns:
    return run_details.latest_runs(session, all_waiting=all_waiting)


@router.get("/runs/{run_id}/details")
def get_run_details(run_id: UUID, session: SessionDep) -> RunDetails:
    return run_details.details(session, run_id)


@router.post("/runs/{run_id}/continue")
def continue_run(run_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey) -> RunRow:
    """A new run for the models that weren't done. It names the first one."""
    return run_once(
        session,
        scope=f"ai.continue:{run_id}",
        key=key,
        request={},
        result_type=RunRow,
        operation=lambda: run_details.row_of(session, runs.go_on(session, actor, run_id)),
    )


@router.post("/runs/put-back")
def put_back_runs(
    body: RunsPutBackRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> RunsPutBack:
    """Undo of cancelling: the same runs, in their old place, with their old 24 hours."""
    return run_once(
        session,
        scope="ai.put_back_runs",
        key=key,
        request=body,
        result_type=RunsPutBack,
        operation=lambda: RunsPutBack(put_back=runs.put_back(session, body.run_ids)),
    )


# ── The older routes; ``/settings`` takes the place of ``/controls`` ────────────────────────────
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
        saved = runs.save_settings(session, actor, body.version, values)

        return ControlsOut.model_validate(saved.row)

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
