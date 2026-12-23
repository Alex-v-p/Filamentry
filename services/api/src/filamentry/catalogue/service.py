"""Public functions of the catalogue. Nobody calls it, except its routes and later the AI."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.catalogue.address import CataloguePage, CatalogueView
from filamentry.catalogue.schemas import (
    CatalogueChoices,
    CatalogueContents,
    CatalogueList,
    CatalogueSuggestions,
    CheckedAgain,
    DeletionOut,
    FitsAnswer,
    GramsAnswer,
    LoadedSpools,
    ModelFacts,
)
from filamentry.library.contracts import BulkResult


def list_models(session: Session, page: CataloguePage) -> CatalogueList:
    raise NotImplementedError


def choices(session: Session, view: CatalogueView) -> CatalogueChoices:
    raise NotImplementedError


def contents(session: Session) -> CatalogueContents:
    raise NotImplementedError


def facts(session: Session, model_ids: Sequence[UUID]) -> list[ModelFacts]:
    raise NotImplementedError


def grams(session: Session, view: CatalogueView) -> GramsAnswer:
    raise NotImplementedError


def fits(session: Session, view: CatalogueView) -> FitsAnswer:
    raise NotImplementedError


def check_again(session: Session, model_ids: Sequence[UUID], *, loaded_only: bool) -> CheckedAgain:
    raise NotImplementedError


def loaded_spools(session: Session) -> LoadedSpools:
    raise NotImplementedError


def suggest(session: Session, text: str) -> CatalogueSuggestions:
    raise NotImplementedError


def archive(
    session: Session, actor: Actor, model_ids: Sequence[UUID], *, archived: bool
) -> BulkResult:
    raise NotImplementedError


def deletion_of(session: Session, model_id: UUID) -> DeletionOut:
    raise NotImplementedError


def delete_model(session: Session, actor: Actor, model_id: UUID) -> None:
    raise NotImplementedError
