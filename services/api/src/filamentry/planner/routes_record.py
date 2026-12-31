"""Record a physical print, including an unscheduled plate or a missed start."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import NotFoundError
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.planner import plan_store
from filamentry.planner.follow import print_log
from filamentry.planner.models import RunRow
from filamentry.printer.attempt_routes import view_of
from filamentry.printer.schemas import AttemptReference, AttemptView, RecordRunRequest

router = APIRouter(prefix="/planner/runs", tags=["planner"])


@router.post("/{run_id}/record", response_model=AttemptView)
def record_run(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    run_id: UUID,
    request: RecordRunRequest,
) -> AttemptView:
    def record() -> AttemptReference:
        plan_store.lock_planner(session)
        run = session.get(RunRow, run_id, populate_existing=True)
        if run is None:
            raise NotFoundError("This plate is no longer in the queue.")

        return print_log.record(session, actor, run.id, run.plate_id, request, key)

    saved = run_once(
        session,
        scope=f"planner.record:{run_id}",
        key=key,
        request=request,
        partial=True,
        operation=record,
        result_type=AttemptReference,
    )
    result = view_of(session, saved.id, saved.undo_id)
    result.plan_changed_at_start = saved.plan_changed_at_start
    return result
