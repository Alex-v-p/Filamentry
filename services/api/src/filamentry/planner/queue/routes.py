"""Save a queue choice independently of calculation and acceptance."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.quick_contracts import QueueCreate, QueueItem, QueuePatch
from filamentry.planner.queue import service

router = APIRouter(prefix="/planner/queue", tags=["planner"])


@router.get("")
def list_queue(session: SessionDep) -> list[QueueItem]:
    return service.list_items(session)


@router.post("")
def add_to_queue(session: SessionDep, key: IdempotencyKey, body: QueueCreate) -> QueueItem:
    return run_once(
        session,
        scope="planner.queue.add",
        key=key,
        request=body,
        result_type=QueueItem,
        operation=lambda: service.add(session, body),
    )


@router.patch("/{item_id}")
def change_queue_item(
    session: SessionDep, key: IdempotencyKey, item_id: UUID, body: QueuePatch
) -> QueueItem:
    return run_once(
        session,
        scope=f"planner.queue.change:{item_id}",
        key=key,
        request=body,
        result_type=QueueItem,
        operation=lambda: service.change(session, item_id, body),
    )
