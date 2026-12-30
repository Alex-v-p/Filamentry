"""Close a transfer manifest, read its receipts, or undo the batch."""

from collections.abc import Sequence
from uuid import UUID

from fastapi import APIRouter

from filamentry.activity.contracts import OWNER
from filamentry.catalogue import service as catalogue
from filamentry.core.database import SessionDep
from filamentry.core.errors import ConflictError
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.imports.drops import service
from filamentry.imports.drops.schemas import DropOut, FinishDrop, UndoDrop

router = APIRouter(prefix="/imports/drops", tags=["imports"])


@router.get("/{drop_id}")
def get_drop(session: SessionDep, drop_id: UUID) -> DropOut:
    return service.summary(session, drop_id)


@router.post("/{drop_id}/finish")
def finish_drop(
    session: SessionDep, key: IdempotencyKey, drop_id: UUID, body: FinishDrop
) -> DropOut:
    return run_once(
        session,
        scope=f"imports.finish_drop:{drop_id}",
        key=key,
        request=body,
        result_type=DropOut,
        operation=lambda: service.finish(
            session, drop_id, body.item_ids, finish_received=body.finish_received
        ),
    )


@router.post("/{drop_id}/undo")
def undo_drop(session: SessionDep, key: IdempotencyKey, drop_id: UUID, body: UndoDrop) -> DropOut:
    def archive(model_ids: Sequence[UUID]) -> UUID | None:
        for model_id in model_ids:
            refusal = catalogue.deletion_of(session, model_id).refusal

            # Our own pending reads can be cancelled in the same transaction.
            if refusal is not None and refusal.code != "being_added":
                raise ConflictError(
                    "A model in this drop is printing or in a project. Its files are still saved.",
                    code=refusal.code,
                )

        result = catalogue.archive(session, OWNER, model_ids, archived=True)

        for item in result.items:
            if item.refusal is not None:
                raise ConflictError(item.refusal.detail, code=item.refusal.code)

        return result.event_id

    return run_once(
        session,
        scope=f"imports.undo_drop:{drop_id}",
        key=key,
        request=body,
        result_type=DropOut,
        operation=lambda: service.undo(session, drop_id, body.basis, archive),
    )
