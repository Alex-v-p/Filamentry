"""Routes for collections, tags, other names and saved searches."""

from collections.abc import Callable
from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.library import service
from filamentry.library.contracts import CollectionInfo, OtherName, SavedChange, TagOverview
from filamentry.library.schemas_names import (
    Change,
    CollectionCreate,
    CollectionRename,
    MergeInto,
    OtherNameCreate,
    OtherNameRename,
    SavedSearchCreate,
    SavedSearchOut,
    SavedSearchUpdate,
    TagCreate,
    TagRename,
)

router = APIRouter()


def _save(
    session: Session,
    scope: str,
    key: str,
    request: BaseModel | dict[str, str],
    operation: Callable[[], SavedChange],
) -> Change:
    return run_once(
        session,
        scope=f"library.{scope}",
        key=key,
        request=request,
        result_type=Change,
        operation=lambda: Change(**asdict(operation())),
    )


# --- Collections --------------------------------------------------------------------------------


@router.get("/collections")
def list_collections(session: SessionDep) -> list[CollectionInfo]:
    """A to Z."""
    return service.list_collections(session)


@router.post("/collections", status_code=201)
def create_collection(session: SessionDep, body: CollectionCreate, key: IdempotencyKey) -> Change:
    return _save(
        session,
        "create_collection",
        key,
        body,
        lambda: service.create_collection(session, OWNER, body.name),
    )


@router.patch("/collections/{collection_id}")
def rename_collection(
    session: SessionDep, collection_id: UUID, body: CollectionRename, key: IdempotencyKey
) -> Change:
    return _save(
        session,
        f"rename_collection:{collection_id}",
        key,
        body,
        lambda: service.rename_collection(
            session, OWNER, collection_id, body.name, version=body.version
        ),
    )


@router.post("/collections/{collection_id}/merge")
def merge_collections(
    session: SessionDep, collection_id: UUID, body: MergeInto, key: IdempotencyKey
) -> Change:
    return _save(
        session,
        f"merge_collections:{collection_id}",
        key,
        body,
        lambda: service.merge_collections(session, OWNER, collection_id, body.into_id),
    )


@router.delete("/collections/{collection_id}")
def delete_collection(session: SessionDep, collection_id: UUID, key: IdempotencyKey) -> Change:
    return _save(
        session,
        f"delete_collection:{collection_id}",
        key,
        {},
        lambda: service.delete_collection(session, OWNER, collection_id),
    )


@router.post("/collections/{collection_id}/opened", status_code=204)
def mark_collection_opened(session: SessionDep, collection_id: UUID, key: IdempotencyKey) -> None:
    """For the collections used last. Looking is not history."""
    change_once(
        session,
        scope=f"library.mark_collection_opened:{collection_id}",
        key=key,
        request={},
        operation=lambda: service.mark_collection_opened(session, collection_id),
    )


# --- Tags ---------------------------------------------------------------------------------------


@router.get("/tags")
def list_tags(session: SessionDep) -> TagOverview:
    return service.list_tags(session)


@router.post("/tags", status_code=201)
def create_tag(session: SessionDep, body: TagCreate, key: IdempotencyKey) -> Change:
    return _save(
        session, "create_tag", key, body, lambda: service.create_tag(session, OWNER, body.name)
    )


@router.patch("/tags/{tag_id}")
def rename_tag(session: SessionDep, tag_id: UUID, body: TagRename, key: IdempotencyKey) -> Change:
    return _save(
        session,
        f"rename_tag:{tag_id}",
        key,
        body,
        lambda: service.rename_tag(session, OWNER, tag_id, body.name, version=body.version),
    )


@router.post("/tags/{tag_id}/merge")
def merge_tags(session: SessionDep, tag_id: UUID, body: MergeInto, key: IdempotencyKey) -> Change:
    return _save(
        session,
        f"merge_tags:{tag_id}",
        key,
        body,
        lambda: service.merge_tags(session, OWNER, tag_id, body.into_id),
    )


@router.delete("/tags/{tag_id}")
def delete_tag(session: SessionDep, tag_id: UUID, key: IdempotencyKey) -> Change:
    """Takes the tag off every model. The models stay."""
    return _save(
        session,
        f"delete_tag:{tag_id}",
        key,
        {},
        lambda: service.delete_tag(session, OWNER, tag_id),
    )


# --- Other names --------------------------------------------------------------------------------


@router.get("/other-names")
def list_other_names(session: SessionDep, limit: Limit = 24, offset: Offset = 0) -> Page[OtherName]:
    """By model, then A to Z. Those of archived models are left out."""
    items, total = service.list_other_names(session, limit=limit, offset=offset)

    return Page(items=items, total=total, limit=limit, offset=offset)


@router.post("/other-names", status_code=201)
def add_other_name(session: SessionDep, body: OtherNameCreate, key: IdempotencyKey) -> Change:
    return _save(
        session,
        "add_other_name",
        key,
        body,
        lambda: service.add_other_name(session, OWNER, body.model_id, body.name),
    )


@router.patch("/other-names/{name_id}")
def rename_other_name(
    session: SessionDep, name_id: UUID, body: OtherNameRename, key: IdempotencyKey
) -> Change:
    return _save(
        session,
        f"rename_other_name:{name_id}",
        key,
        body,
        lambda: service.rename_other_name(session, OWNER, name_id, body.name, version=body.version),
    )


@router.post("/other-names/{name_id}/merge")
def merge_other_names(
    session: SessionDep, name_id: UUID, body: MergeInto, key: IdempotencyKey
) -> Change:
    """Only into another name of the same model."""
    return _save(
        session,
        f"merge_other_names:{name_id}",
        key,
        body,
        lambda: service.merge_other_names(session, OWNER, name_id, body.into_id),
    )


@router.delete("/other-names/{name_id}")
def delete_other_name(session: SessionDep, name_id: UUID, key: IdempotencyKey) -> Change:
    return _save(
        session,
        f"delete_other_name:{name_id}",
        key,
        {},
        lambda: service.delete_other_name(session, OWNER, name_id),
    )


# --- Saved searches -----------------------------------------------------------------------------


@router.get("/saved-searches")
def list_saved_searches(session: SessionDep) -> list[SavedSearchOut]:
    """A to Z."""
    return service.list_saved_searches(session)


@router.post("/saved-searches", status_code=201)
def create_saved_search(
    session: SessionDep, body: SavedSearchCreate, key: IdempotencyKey
) -> Change:
    """A name that is used is refused with ``name_taken``; the context has its ID and version."""
    return _save(
        session,
        "create_saved_search",
        key,
        body,
        lambda: service.create_saved_search(session, OWNER, body.name, body.filters),
    )


@router.put("/saved-searches/{search_id}")
def update_saved_search(
    session: SessionDep, search_id: UUID, body: SavedSearchUpdate, key: IdempotencyKey
) -> Change:
    return _save(
        session,
        f"update_saved_search:{search_id}",
        key,
        body,
        lambda: service.update_saved_search(
            session, OWNER, search_id, body.name, body.filters, version=body.version
        ),
    )


@router.delete("/saved-searches/{search_id}")
def delete_saved_search(session: SessionDep, search_id: UUID, key: IdempotencyKey) -> Change:
    return _save(
        session,
        f"delete_saved_search:{search_id}",
        key,
        {},
        lambda: service.delete_saved_search(session, OWNER, search_id),
    )
