"""Routes that change several models in one request.

The undo of an entry, ``POST /library/undo/{event_id}``, is in ``catalogue/routes.py``: it can
archive models again, and the library can't see plans and prints.
"""

from fastapi import APIRouter

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.errors import ConflictError, DomainError, NotFoundError, Problem
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.library import service
from filamentry.library.contracts import BulkItem, BulkResult
from filamentry.library.schemas_names import (
    BulkAnswer,
    BulkCollections,
    BulkFavourites,
    BulkItemOut,
    BulkTags,
)

router = APIRouter()


def bulk_answer(result: BulkResult) -> BulkAnswer:
    return BulkAnswer(
        items=[_item(item) for item in result.items],
        changed=result.changed,
        event_id=result.event_id,
    )


def _item(item: BulkItem) -> BulkItemOut:
    if item.refusal is None:
        return BulkItemOut(id=item.model_id, name=item.name, state="done", problem=None)

    kind: type[DomainError] = NotFoundError if item.name is None else ConflictError
    problem = Problem(
        title=kind.title,
        status=kind.status,
        code=item.refusal.code,
        detail=item.refusal.detail,
        about_key=True,
    )

    return BulkItemOut(id=item.model_id, name=item.name, state="refused", problem=problem)


@router.post("/bulk/tags")
def bulk_tags(session: SessionDep, body: BulkTags, key: IdempotencyKey) -> BulkAnswer:
    return run_once(
        session,
        scope="library.bulk_tags",
        key=key,
        request=body,
        result_type=BulkAnswer,
        operation=lambda: bulk_answer(
            service.bulk_tags(session, OWNER, body.model_ids, body.add, body.remove)
        ),
    )


@router.post("/bulk/collections")
def bulk_collections(session: SessionDep, body: BulkCollections, key: IdempotencyKey) -> BulkAnswer:
    return run_once(
        session,
        scope="library.bulk_collections",
        key=key,
        request=body,
        result_type=BulkAnswer,
        operation=lambda: bulk_answer(
            service.bulk_collections(session, OWNER, body.model_ids, body.add, body.remove)
        ),
    )


@router.post("/bulk/favourites")
def bulk_favourites(session: SessionDep, body: BulkFavourites, key: IdempotencyKey) -> BulkAnswer:
    return run_once(
        session,
        scope="library.bulk_favourites",
        key=key,
        request=body,
        result_type=BulkAnswer,
        operation=lambda: bulk_answer(
            service.bulk_favourites(session, OWNER, body.model_ids, body.favourite)
        ),
    )
