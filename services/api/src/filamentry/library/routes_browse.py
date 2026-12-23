"""Routes for browsing: the list with its filters, searching and what helps while typing."""

from typing import Annotated, override
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import Field

from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once
from filamentry.core.pagination import Limit, Offset
from filamentry.library import service
from filamentry.library.contracts import (
    FilterChoices,
    LibraryCounts,
    LibraryQuery,
    NameOffer,
    NearMisses,
    PrintOutcome,
    RecentSearch,
    Suggestions,
)
from filamentry.library.old_answers import OldFacets, old_facets, with_old_names
from filamentry.library.plain_text import Text
from filamentry.library.saved_filters import LONGEST_SEARCH, LibraryView
from filamentry.library.schemas_browse import ModelList, NameDecline, SearchText

router = APIRouter()


class LibraryPage(LibraryView):
    """The filters with the part of the list to show. One model, so each field is a parameter."""

    limit: Limit = 50
    offset: Offset = 0

    # See ``old_answers.py``.
    material: Text | None = Field(None, deprecated=True)
    last_outcome: PrintOutcome | None = Field(None, deprecated=True)

    @override
    def query(self) -> LibraryQuery:
        values = self.model_dump(include={"material", "last_outcome"})

        return with_old_names(super().query(), **values)


ViewDep = Annotated[LibraryView, Query()]


@router.get("/models")
def list_models(session: SessionDep, view: Annotated[LibraryPage, Query()]) -> ModelList:
    ranking = service.ranked_models(session, view.query())
    shown = ranking.model_ids[view.offset : view.offset + view.limit]

    return ModelList(
        items=service.model_summaries(session, shown, ranking.reasons),
        total=len(ranking.model_ids),
        limit=view.limit,
        offset=view.offset,
        search=ranking.search,
    )


@router.get("/choices")
def get_choices(session: SessionDep, view: ViewDep) -> FilterChoices:
    """Every choice of the filters, with what it would leave of the list."""
    return service.filter_choices(session, view.query())


@router.get("/facets", deprecated=True)
def get_facets(session: SessionDep) -> OldFacets:
    """See ``old_answers.py``."""
    return old_facets(service.filter_choices(session, LibraryQuery()))


@router.get("/counts")
def get_counts(session: SessionDep) -> LibraryCounts:
    """The numbers of the contents list."""
    return service.library_counts(session)


@router.get("/suggestions")
def get_suggestions(
    session: SessionDep, text: Annotated[Text, Query(max_length=LONGEST_SEARCH)]
) -> Suggestions:
    return service.suggest(session, text)


@router.get("/near-misses")
def get_near_misses(session: SessionDep, view: ViewDep) -> NearMisses:
    """What to offer when this search or these filters find nothing."""
    return service.near_misses(session, view.query())


@router.get("/recent-searches")
def list_recent_searches(session: SessionDep) -> list[RecentSearch]:
    """The last 8 different searches, newest first."""
    return service.recent_searches(session)


@router.post("/recent-searches", status_code=204)
def record_search(session: SessionDep, body: SearchText, key: IdempotencyKey) -> None:
    """For a search that was started with Enter or by choosing a row, not while typing."""
    change_once(
        session,
        scope="library.record_search",
        key=key,
        request=body,
        operation=lambda: service.record_search(session, body.text),
    )


@router.delete("/recent-searches", status_code=204)
def clear_recent_searches(session: SessionDep, key: IdempotencyKey) -> None:
    change_once(
        session,
        scope="library.clear_recent_searches",
        key=key,
        request={},
        operation=lambda: service.clear_recent_searches(session),
    )


@router.get("/name-offer")
def get_name_offer(session: SessionDep, model_id: UUID) -> NameOffer | None:
    """Words to offer as another name of the model that was just opened, if there are any."""
    return service.name_offer(session, model_id)


@router.post("/name-offer/decline", status_code=204)
def decline_name_offer(session: SessionDep, body: NameDecline, key: IdempotencyKey) -> None:
    change_once(
        session,
        scope="library.decline_name_offer",
        key=key,
        request=body,
        operation=lambda: service.decline_name(session, body.model_id, body.text),
    )
