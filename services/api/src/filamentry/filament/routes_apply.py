"""Use the grams shown by a saved reading, independently of the print result."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.quick_contracts import UndoRef
from filamentry.filament.schemas_weighing import AppliedReading, ApplyReading
from filamentry.printer import from_weighing

router = APIRouter(prefix="/filament/weigh-ins", tags=["filament"])


@router.post("/{weigh_in_id}/apply")
def apply_weigh_in(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    weigh_in_id: UUID,
    request: ApplyReading,
) -> AppliedReading:
    def apply() -> AppliedReading:
        used_g, event_id = from_weighing.apply_measurement(
            session,
            actor,
            weigh_in_id,
            request.attempt_id,
            version=request.version,
            basis=request.basis,
            request_key=key,
        )
        return AppliedReading(
            used_g=used_g, event_id=event_id, undo=UndoRef(kind="filament", id=event_id)
        )

    return run_once(
        session,
        scope=f"filament.apply:{weigh_in_id}",
        key=key,
        request=request,
        result_type=AppliedReading,
        operation=apply,
    )
