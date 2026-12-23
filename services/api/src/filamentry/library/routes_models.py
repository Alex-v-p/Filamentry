"""Routes for models: browsing, editing, tags, collections and source links."""

from dataclasses import asdict
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.library import service, views
from filamentry.library.contracts import (
    FitResult,
    LibraryQuery,
    LibrarySort,
    NewModel,
    PrintOutcome,
)
from filamentry.library.facets import facets
from filamentry.library.memberships import list_collection_names
from filamentry.library.schemas import (
    ArchivedState,
    BulkChange,
    BulkDone,
    Done,
    Facets,
    FavouriteState,
    LinkMatch,
    LinkMatches,
    ModelCreate,
    ModelCreated,
    ModelDetail,
    ModelSummary,
    ModelUpdate,
    SourceSaved,
    SourceWrite,
    TagDecision,
    TagLock,
    TagName,
    Text,
)

router = APIRouter()


def library_query(
    text: Annotated[Text | None, Query(max_length=500)] = None,
    tag: Annotated[list[Text] | None, Query()] = None,
    collection: Text | None = None,
    creator: Text | None = None,
    material: Text | None = None,
    colour_name: Text | None = None,
    printer_name: Text | None = None,
    fit: FitResult | None = None,
    last_outcome: PrintOutcome | None = None,
    min_size_mm: Annotated[Decimal | None, Query(ge=0)] = None,
    max_size_mm: Annotated[Decimal | None, Query(ge=0)] = None,
    favourites_only: bool = False,
    recent_only: bool = False,
    include_archived: bool = False,
    archived_only: bool = False,
    sort: LibrarySort | None = None,
) -> LibraryQuery:
    return LibraryQuery(
        text=text,
        tags=tuple(tag or ()),
        collection=collection,
        creator=creator,
        material=material,
        colour_name=colour_name,
        printer_name=printer_name,
        fit=fit,
        last_outcome=last_outcome,
        min_size_mm=min_size_mm,
        max_size_mm=max_size_mm,
        favourites_only=favourites_only,
        recent_only=recent_only,
        include_archived=include_archived,
        archived_only=archived_only,
        sort=sort,
    )


QueryDep = Annotated[LibraryQuery, Depends(library_query)]


def _link_matches(session: Session, url: str, own_id: UUID | None = None) -> list[LinkMatch]:
    return [
        LinkMatch(**asdict(match))
        for match in service.saved_elsewhere(session, url)
        if match.model_id != own_id
    ]


@router.get("/models")
def list_models(
    session: SessionDep, query: QueryDep, limit: Limit = 50, offset: Offset = 0
) -> Page[ModelSummary]:
    items, total = views.list_models(session, query, limit=limit, offset=offset)

    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/facets")
def get_facets(session: SessionDep, query: QueryDep) -> Facets:
    return facets(session, query)


@router.get("/collections")
def list_collections(session: SessionDep) -> list[str]:
    return list_collection_names(session)


@router.post("/models", status_code=201)
def create_model(session: SessionDep, body: ModelCreate, key: IdempotencyKey) -> ModelCreated:
    def operation() -> ModelCreated:
        values = body.model_dump()

        for name in ("tags", "aliases", "collections"):
            values[name] = tuple(values[name])

        created = service.create_model(session, OWNER, NewModel(**values))
        same_link = (
            _link_matches(session, body.source_url, created.model_id) if body.source_url else []
        )

        return ModelCreated(model_id=created.model_id, part_id=created.part_id, same_link=same_link)

    return run_once(
        session,
        scope="library.create_model",
        key=key,
        request=body,
        result_type=ModelCreated,
        operation=operation,
    )


@router.get("/models/{model_id}")
def get_model(session: SessionDep, model_id: UUID) -> ModelDetail:
    return views.model_detail(session, model_id)


@router.patch("/models/{model_id}")
def update_model(
    session: SessionDep, model_id: UUID, body: ModelUpdate, key: IdempotencyKey
) -> ModelDetail:
    details = service.ModelDetails(**body.model_dump(exclude={"version", "aliases", "collections"}))
    change_once(
        session,
        scope=f"library.update_model:{model_id}",
        key=key,
        request=body,
        operation=lambda: service.update_model(
            session,
            OWNER,
            model_id,
            version=body.version,
            details=details,
            aliases=body.aliases,
            collections=body.collections,
        ),
    )
    session.flush()

    return views.model_detail(session, model_id)


@router.put("/models/{model_id}/favourite")
def set_favourite(
    session: SessionDep, model_id: UUID, body: FavouriteState, key: IdempotencyKey
) -> Done:
    change_once(
        session,
        scope=f"library.favourite:{model_id}",
        key=key,
        request=body,
        operation=lambda: service.set_favourite(session, OWNER, model_id, body.favourite),
    )

    return Done(id=model_id)


@router.post("/models/{model_id}/opened")
def mark_opened(session: SessionDep, model_id: UUID) -> Done:
    service.mark_opened(session, model_id)

    return Done(id=model_id)


@router.put("/models/{model_id}/archived")
def set_archived(
    session: SessionDep, model_id: UUID, body: ArchivedState, key: IdempotencyKey
) -> Done:
    change_once(
        session,
        scope=f"library.archived:{model_id}",
        key=key,
        request=body,
        operation=lambda: service.set_archived(session, OWNER, model_id, body.archived),
    )

    return Done(id=model_id)


@router.post("/models/{model_id}/tags")
def add_tag(session: SessionDep, model_id: UUID, body: TagName, key: IdempotencyKey) -> Done:
    change_once(
        session,
        scope=f"library.add_tag:{model_id}",
        key=key,
        request=body,
        operation=lambda: service.add_tag(session, OWNER, model_id, body.tag),
    )

    return Done(id=model_id)


@router.post("/models/{model_id}/tags/remove")
def remove_tag(session: SessionDep, model_id: UUID, body: TagName, key: IdempotencyKey) -> Done:
    change_once(
        session,
        scope=f"library.remove_tag:{model_id}",
        key=key,
        request=body,
        operation=lambda: service.remove_tag(session, OWNER, model_id, body.tag),
    )

    return Done(id=model_id)


@router.put("/models/{model_id}/tags/lock")
def set_tag_lock(session: SessionDep, model_id: UUID, body: TagLock, key: IdempotencyKey) -> Done:
    change_once(
        session,
        scope=f"library.tag_lock:{model_id}",
        key=key,
        request=body,
        operation=lambda: service.set_tag_lock(session, OWNER, model_id, body.tag, body.locked),
    )

    return Done(id=model_id)


@router.post("/tag-proposals/{proposal_id}/decision")
def decide_tag(
    session: SessionDep, proposal_id: UUID, body: TagDecision, key: IdempotencyKey
) -> Done:
    change_once(
        session,
        scope=f"library.decide_tag:{proposal_id}",
        key=key,
        request=body,
        operation=lambda: service.decide_tag(
            session, OWNER, proposal_id, accept=body.accept, logged_by_ai_module=False
        ),
    )

    return Done(id=proposal_id)


@router.post("/bulk/tags")
def bulk_tags(session: SessionDep, body: BulkChange, key: IdempotencyKey) -> BulkDone:
    def operation() -> BulkDone:
        count = service.bulk_tags(session, OWNER, body.model_ids, body.add, body.remove)

        return BulkDone(models=count)

    return run_once(
        session,
        scope="library.bulk_tags",
        key=key,
        request=body,
        result_type=BulkDone,
        operation=operation,
    )


@router.post("/bulk/collections")
def bulk_collections(session: SessionDep, body: BulkChange, key: IdempotencyKey) -> BulkDone:
    def operation() -> BulkDone:
        count = service.bulk_collections(session, OWNER, body.model_ids, body.add, body.remove)

        return BulkDone(models=count)

    return run_once(
        session,
        scope="library.bulk_collections",
        key=key,
        request=body,
        result_type=BulkDone,
        operation=operation,
    )


@router.get("/links/check")
def check_link(session: SessionDep, url: Annotated[Text, Query(max_length=2000)]) -> LinkMatches:
    """Whether a link is already saved, also when it is written a bit differently."""
    return LinkMatches(matches=_link_matches(session, url))


@router.get("/links/for-file")
def links_for_file(
    session: SessionDep, file_name: Annotated[Text, Query(max_length=500)]
) -> LinkMatches:
    """Saved links without files that an uploaded file name probably belongs to."""
    matches = service.link_only_matches(session, file_name)

    return LinkMatches(matches=[LinkMatch(**asdict(match)) for match in matches])


@router.post("/models/{model_id}/sources", status_code=201)
def add_source(
    session: SessionDep, model_id: UUID, body: SourceWrite, key: IdempotencyKey
) -> SourceSaved:
    def operation() -> SourceSaved:
        already_saved = service.find_source(session, model_id, body.url) is not None
        link_id = service.add_source(session, OWNER, model_id, body.url, body.label)

        return SourceSaved(
            id=link_id,
            already_saved=already_saved,
            same_link=_link_matches(session, body.url, model_id),
        )

    return run_once(
        session,
        scope=f"library.add_source:{model_id}",
        key=key,
        request=body,
        result_type=SourceSaved,
        operation=operation,
    )


@router.put("/sources/{source_id}")
def update_source(
    session: SessionDep, source_id: UUID, body: SourceWrite, key: IdempotencyKey
) -> Done:
    change_once(
        session,
        scope=f"library.update_source:{source_id}",
        key=key,
        request=body,
        operation=lambda: service.update_source(session, OWNER, source_id, body.url, body.label),
    )

    return Done(id=source_id)


@router.delete("/sources/{source_id}")
def remove_source(session: SessionDep, source_id: UUID, key: IdempotencyKey) -> Done:
    change_once(
        session,
        scope=f"library.remove_source:{source_id}",
        key=key,
        request={},
        operation=lambda: service.remove_source(session, OWNER, source_id),
    )

    return Done(id=source_id)
