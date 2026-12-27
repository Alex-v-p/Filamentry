"""HTTP routes of the catalogue. Thin: validation and calls to the service."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query
from fastapi.responses import Response

from filamentry.auth.dependencies import OwnerDep
from filamentry.catalogue import service
from filamentry.catalogue.address import CataloguePage, CatalogueView
from filamentry.catalogue.answers import bulk_answer
from filamentry.catalogue.routes_model import router as model_router
from filamentry.catalogue.routes_parts import router as parts_router
from filamentry.catalogue.routes_print_again import router as print_again_router
from filamentry.catalogue.schemas import (
    ArchiveRequest,
    CatalogueChoices,
    CatalogueContents,
    CatalogueList,
    CatalogueSuggestions,
    CheckAgain,
    CheckedAgain,
    DeletionOut,
    DoneSeveral,
    FitsAnswer,
    GramsAnswer,
    LoadedSpools,
    ModelDeleted,
    ModelFacts,
    UndoSeveral,
)
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.imports import service as imports
from filamentry.imports.contracts import PreviewVersion
from filamentry.imports.schemas_adding import ImportDetailOut
from filamentry.library.plain_text import Text
from filamentry.library.saved_filters import LONGEST_SEARCH
from filamentry.library.schemas import Done
from filamentry.library.schemas_names import BulkAnswer
from filamentry.printer.routes_history import router as history_router

catalogue_router = APIRouter(prefix="/catalogue", tags=["catalogue"])
# Routes of the library that need what only the catalogue can see. The web finds them there.
library_router = APIRouter(prefix="/library", tags=["library"])
# And one of the imports, for the same reason.
imports_router = APIRouter(prefix="/imports", tags=["imports"])

ViewDep = Annotated[CatalogueView, Query()]


@catalogue_router.get("/models")
def list_models(session: SessionDep, page: Annotated[CataloguePage, Query()]) -> CatalogueList:
    return service.list_models(session, page)


@catalogue_router.get("/choices")
def get_choices(session: SessionDep, view: ViewDep) -> CatalogueChoices:
    """Every choice of the filters, with what it would leave of the list."""
    return service.choices(session, view)


@catalogue_router.get("/contents")
def get_contents(session: SessionDep) -> CatalogueContents:
    """The contents list beside the grid, with all its numbers."""
    return service.contents(session)


@catalogue_router.get("/facts")
def get_facts(
    session: SessionDep, model_ids: Annotated[list[UUID], Query(min_length=1, max_length=100)]
) -> list[ModelFacts]:
    """What fills in on the tiles after the list itself."""
    return service.facts(session, model_ids)


@catalogue_router.get("/grams")
def get_grams(session: SessionDep, view: ViewDep) -> GramsAnswer:
    """The rows of the filter "Filament needed"."""
    return service.grams(session, view)


@catalogue_router.get("/fits")
def get_fits(session: SessionDep, view: ViewDep) -> FitsAnswer:
    """ "Fits filament on hand" for the models that pass the other filters."""
    return service.fits(session, view)


@catalogue_router.post("/fits/check-again")
def check_again(session: SessionDep, body: CheckAgain, key: IdempotencyKey) -> CheckedAgain:
    """Checks only these models, so each of them gets more time.

    It changes nothing. It takes a key because every POST of the app does: the page can then look
    up an answer that got lost.
    """
    return run_once(
        session,
        scope="catalogue.check_again",
        key=key,
        request=body,
        result_type=CheckedAgain,
        operation=lambda: service.check_again(
            session, body.model_ids, loaded_only=body.loaded_only
        ),
    )


@catalogue_router.get("/slots")
def get_slots(session: SessionDep) -> LoadedSpools:
    """What is in the printer now, for "Only spools in the printer"."""
    return service.loaded_spools(session)


@catalogue_router.get("/suggestions")
def get_suggestions(
    session: SessionDep, text: Annotated[Text, Query(max_length=LONGEST_SEARCH)]
) -> CatalogueSuggestions:
    return service.suggest(session, text)


@catalogue_router.post("/archive")
def archive(
    session: SessionDep, actor: OwnerDep, body: ArchiveRequest, key: IdempotencyKey
) -> BulkAnswer:
    """Archives models or puts them back. One that is printing now is refused, the others go on."""
    return run_once(
        session,
        scope="catalogue.archive",
        key=key,
        request=body,
        result_type=BulkAnswer,
        operation=lambda: bulk_answer(
            service.archive(session, actor, body.model_ids, archived=body.archived)
        ),
    )


@catalogue_router.get("/models/{model_id}/deletion")
def get_deletion(session: SessionDep, model_id: UUID) -> DeletionOut:
    """What deleting it for good removes and what stays, and why it isn't possible now."""
    return service.deletion_of(session, model_id)


@catalogue_router.delete("/models/{model_id}")
def delete_model(
    session: SessionDep, actor: OwnerDep, model_id: UUID, key: IdempotencyKey
) -> ModelDeleted:
    """Deletes an archived model for good, completely or not at all. It has no undo."""

    def delete() -> ModelDeleted:
        service.delete_model(session, actor, model_id)

        return ModelDeleted(id=model_id)

    return run_once(
        session,
        scope=f"catalogue.delete_model:{model_id}",
        key=key,
        request={},
        result_type=ModelDeleted,
        operation=delete,
    )


@library_router.get("/files/{stored_file_id}/thumbnail", response_class=Response)
def get_thumbnail(
    session: SessionDep,
    stored_file_id: UUID,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    return service.thumbnail(session, stored_file_id, if_none_match)


@library_router.get("/files/{stored_file_id}/preview", response_class=Response)
def get_preview(
    session: SessionDep,
    stored_file_id: UUID,
    version: PreviewVersion = PreviewVersion.LIGHT,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """The 3D view. `full` has every triangle; a 404 `preview_not_ready` says since when it is being
    made."""
    return service.preview(session, stored_file_id, version, if_none_match)


@library_router.post("/undo/{event_id}")
def undo(session: SessionDep, actor: OwnerDep, event_id: UUID, key: IdempotencyKey) -> Done:
    """Undoes one entry of the library, or an undo. The answer has the new entry, to put it back.

    Refused as a whole when it would archive a model that can't be archived now.
    """
    return run_once(
        session,
        scope=f"library.undo:{event_id}",
        key=key,
        request={},
        result_type=Done,
        operation=lambda: Done(id=event_id, event_id=service.undo(session, actor, event_id)),
    )


@library_router.post("/undo")
def undo_several(
    session: SessionDep, actor: OwnerDep, body: UndoSeveral, key: IdempotencyKey
) -> DoneSeveral:
    """Undoes every try of one action at once, completely or not at all."""
    return run_once(
        session,
        scope="library.undo_several",
        key=key,
        request=body,
        result_type=DoneSeveral,
        operation=lambda: DoneSeveral(
            event_ids=service.undo_several(session, actor, body.event_ids)
        ),
    )


@imports_router.post("/files/{import_id}/take-back")
def take_back_import(
    session: SessionDep, actor: OwnerDep, key: IdempotencyKey, import_id: UUID
) -> ImportDetailOut:
    """ "Undo" of adding: the file waits for the owner again."""
    change_once(
        session,
        scope=f"imports.take_back:{import_id}",
        key=key,
        request={},
        operation=lambda: service.take_back_file(session, actor, import_id),
    )
    session.flush()

    return imports.import_detail(session, import_id)


for sub_router in (model_router, print_again_router, parts_router):
    catalogue_router.include_router(sub_router)

router = APIRouter()
router.include_router(catalogue_router)
router.include_router(library_router)
router.include_router(imports_router)
router.include_router(history_router)
