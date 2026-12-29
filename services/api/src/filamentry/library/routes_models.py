"""Routes for one model: editing, tags and source links."""

from collections.abc import Callable
from dataclasses import asdict
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.errors import InvalidInputError, Issue
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.library import service, views
from filamentry.library.contracts import NewModel
from filamentry.library.plain_text import Text
from filamentry.library.schemas import (
    Done,
    FavouriteState,
    LinkMatch,
    LinkMatches,
    ModelCreate,
    ModelCreated,
    ModelDetail,
    ModelUpdate,
    NewTag,
    SourceSaved,
    SourceWrite,
    TagDecision,
    TagLock,
    TagName,
)
from filamentry.library.schemas_browse import ModelOpened
from filamentry.library.sources import saved_source_for_create, title_from_source
from filamentry.library.text import check_url

router = APIRouter()


def _save(
    session: Session,
    scope: str,
    key: str,
    request: BaseModel,
    model_id: UUID,
    operation: Callable[[], UUID | None],
) -> Done:
    """One change of a model. ``operation`` returns its entry in the history, if it wrote one."""
    return run_once(
        session,
        scope=f"library.{scope}:{model_id}",
        key=key,
        request=request,
        result_type=Done,
        operation=lambda: Done(id=model_id, event_id=operation()),
    )


def _link_matches(session: Session, url: str, own_id: UUID | None = None) -> list[LinkMatch]:
    return [
        LinkMatch(**asdict(match))
        for match in service.saved_elsewhere(session, url)
        if match.model_id != own_id
    ]


@router.post("/models", status_code=201)
def create_model(session: SessionDep, body: ModelCreate, key: IdempotencyKey) -> ModelCreated:
    def operation() -> ModelCreated:
        values = body.model_dump(exclude={"keep_separate"})
        url = body.source_url

        if url is not None:
            try:
                url = check_url(url)
            except InvalidInputError:
                detail = "Paste a web address, for example https://example.com/model."
                raise InvalidInputError(
                    detail, issues=[Issue(code="source_url", field="source_url", message=detail)]
                ) from None

            match = saved_source_for_create(session, url, reuse=not body.keep_separate)

            if match is not None:
                part = service.parts_of(session, match.model_id)[0]

                return ModelCreated(
                    model_id=match.model_id,
                    part_id=part.part_id,
                    model_name=match.model_name,
                    already_saved=True,
                )

        name = (body.name or "").strip() or (title_from_source(url) if url else "")

        if not name:
            detail = "Enter a name or paste a web address."
            raise InvalidInputError(
                detail, issues=[Issue(code="name", field="name", message=detail)]
            )

        values.update(name=name, source_url=url)

        for field in ("tags", "aliases", "collections"):
            values[field] = tuple(values[field])

        created = service.create_model(session, OWNER, NewModel(**values))
        same_link = _link_matches(session, url, created.model_id) if url else []

        return ModelCreated(
            model_id=created.model_id, part_id=created.part_id, model_name=name, same_link=same_link
        )

    request = body.model_dump(exclude={"keep_separate"})
    request.update(body.model_dump(include={"keep_separate"}, exclude_unset=True))

    return run_once(
        session,
        scope="library.create_model",
        key=key,
        request=request,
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
    return _save(
        session,
        "favourite",
        key,
        body,
        model_id,
        lambda: service.set_favourite(session, OWNER, model_id, body.favourite),
    )


@router.post("/models/{model_id}/opened")
def mark_opened(session: SessionDep, model_id: UUID, body: ModelOpened | None = None) -> Done:
    service.mark_opened(session, model_id, search_text=body.search_text if body else None)

    return Done(id=model_id)


@router.post("/models/{model_id}/tags")
def add_tag(session: SessionDep, model_id: UUID, body: NewTag, key: IdempotencyKey) -> Done:
    return _save(
        session,
        "add_tag",
        key,
        body,
        model_id,
        lambda: service.add_tag(session, OWNER, model_id, body.tag),
    )


@router.post("/models/{model_id}/tags/remove")
def remove_tag(session: SessionDep, model_id: UUID, body: TagName, key: IdempotencyKey) -> Done:
    return _save(
        session,
        "remove_tag",
        key,
        body,
        model_id,
        lambda: service.remove_tag(session, OWNER, model_id, body.tag),
    )


@router.put("/models/{model_id}/tags/lock")
def set_tag_lock(session: SessionDep, model_id: UUID, body: TagLock, key: IdempotencyKey) -> Done:
    return _save(
        session,
        "tag_lock",
        key,
        body,
        model_id,
        lambda: service.set_tag_lock(session, OWNER, model_id, body.tag, body.locked),
    )


@router.post("/tag-proposals/{proposal_id}/decision")
def decide_tag(
    session: SessionDep, proposal_id: UUID, body: TagDecision, key: IdempotencyKey
) -> Done:
    def operation() -> Done:
        event_id = service.decide_tag(
            session, OWNER, proposal_id, accept=body.accept, logged_by_ai_module=False
        )

        return Done(id=proposal_id, event_id=event_id)

    return run_once(
        session,
        scope=f"library.decide_tag:{proposal_id}",
        key=key,
        request=body,
        result_type=Done,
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
        link_id = service.add_source(
            session, OWNER, model_id, body.url, body.label, version_text=body.version_text
        )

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
    def operation() -> Done:
        event_id = service.update_source(
            session, OWNER, source_id, body.url, body.label, version_text=body.version_text
        )

        return Done(id=source_id, event_id=event_id)

    return run_once(
        session,
        scope=f"library.update_source:{source_id}",
        key=key,
        request=body,
        result_type=Done,
        operation=operation,
    )


@router.delete("/sources/{source_id}")
def remove_source(session: SessionDep, source_id: UUID, key: IdempotencyKey) -> Done:
    def operation() -> Done:
        return Done(id=source_id, event_id=service.remove_source(session, OWNER, source_id))

    return run_once(
        session,
        scope=f"library.remove_source:{source_id}",
        key=key,
        request={},
        result_type=Done,
        operation=operation,
    )
