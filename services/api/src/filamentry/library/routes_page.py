"""Routes for what the page of one model saves: fit, unit, size, details and related models."""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.library import service
from filamentry.library.contracts import FitSave, MeasuredSize, ModelEdit, UnitSave
from filamentry.library.pictures import picture
from filamentry.library.schemas import Done, TagName
from filamentry.library.schemas_page import (
    DetailsForm,
    FitForm,
    LinkState,
    MeasuredSides,
    ModelSizeForm,
    OwnTagsForm,
    RelatedForm,
    UnitForm,
)

router = APIRouter()


def _save(
    session: Session,
    scope: str,
    key: str,
    request: BaseModel,
    record_id: UUID,
    operation: Callable[[], UUID | None],
) -> Done:
    """``operation`` returns its entry in the history, or None when nothing had to change."""
    return run_once(
        session,
        scope=f"library.{scope}:{record_id}",
        key=key,
        request=request,
        result_type=Done,
        operation=lambda: Done(id=record_id, event_id=operation()),
    )


def _measured(sides: MeasuredSides | None) -> MeasuredSize | None:
    return None if sides is None else MeasuredSize(sides.x, sides.y, sides.z)


@router.put("/revisions/{revision_id}/fit")
def save_fit(session: SessionDep, revision_id: UUID, body: FitForm, key: IdempotencyKey) -> Done:
    """ "Did it fit?": the whole form in one save."""
    form = FitSave(
        verdict=body.verdict,
        version=body.version,
        reasons=tuple(body.reasons),
        other_reason=body.other_reason,
        note=body.note,
        noted_on=body.noted_on,
        attempt_id=body.attempt_id,
        measured=_measured(body.measured_mm),
        use_now=body.use_now,
    )

    return _save(
        session,
        "save_fit",
        key,
        body,
        revision_id,
        lambda: service.save_fit(session, OWNER, revision_id, form),
    )


@router.put("/revisions/{revision_id}/unit")
def set_unit(session: SessionDep, revision_id: UUID, body: UnitForm, key: IdempotencyKey) -> Done:
    form = UnitSave(
        version=body.version,
        choice=body.choice,
        measured=_measured(body.measured_mm),
        also_revision_ids=tuple(body.also_revision_ids),
    )

    return _save(
        session,
        "set_unit",
        key,
        body,
        revision_id,
        lambda: service.set_unit(session, OWNER, revision_id, form),
    )


@router.put("/models/{model_id}/size")
def set_model_size(
    session: SessionDep, model_id: UUID, body: ModelSizeForm, key: IdempotencyKey
) -> Done:
    """The size of a model that has no revision yet."""
    return _save(
        session,
        "set_model_size",
        key,
        body,
        model_id,
        lambda: service.set_model_size(
            session, OWNER, model_id, version=body.version, size=_measured(body.measured_mm)
        ),
    )


@router.put("/models/{model_id}/details")
def save_details(
    session: SessionDep, model_id: UUID, body: DetailsForm, key: IdempotencyKey
) -> Done:
    """The form "Edit". Changed elsewhere meanwhile: 409 with the present values in ``context``."""
    form = ModelEdit(
        basis=body.basis,
        name=body.name,
        description=body.description,
        creator=body.creator,
        licence=body.licence,
        notes=body.notes,
        other_names=tuple(body.other_names),
        collections=tuple(body.collections),
        tags=tuple(body.tags),
        has_link_field="link" in body.model_fields_set,
        link=body.link,
    )

    return _save(
        session,
        "save_details",
        key,
        body,
        model_id,
        lambda: service.save_details(session, OWNER, model_id, form),
    )


@router.put("/models/{model_id}/related/{other_id}")
def answer_related(
    session: SessionDep, model_id: UUID, other_id: UUID, body: RelatedForm, key: IdempotencyKey
) -> Done:
    """ "Link the two" or "Not related". It is asked once per pair."""
    return _save(
        session,
        f"answer_related:{other_id}",
        key,
        body,
        model_id,
        lambda: service.answer_related(session, OWNER, model_id, other_id, body.answer),
    )


@router.put("/models/{model_id}/own-tags")
def set_own_tags_only(
    session: SessionDep, model_id: UUID, body: OwnTagsForm, key: IdempotencyKey
) -> Done:
    """ "Keep my own tags", or allow suggestions again."""
    return _save(
        session,
        "own_tags_only",
        key,
        body,
        model_id,
        lambda: service.set_own_tags_only(session, OWNER, model_id, body.own_tags_only),
    )


@router.post("/models/{model_id}/tags/keep")
def keep_tag(session: SessionDep, model_id: UUID, body: TagName, key: IdempotencyKey) -> Done:
    """ "Keep as mine", for a tag that AI added."""
    return _save(
        session,
        "keep_tag",
        key,
        body,
        model_id,
        lambda: service.keep_tag(session, OWNER, model_id, body.tag),
    )


@router.put("/sources/{source_id}/working")
def mark_source(session: SessionDep, source_id: UUID, body: LinkState, key: IdempotencyKey) -> Done:
    """The owner says whether the address still works; the app never opens it."""
    return _save(
        session,
        "mark_source",
        key,
        body,
        source_id,
        lambda: service.mark_source(session, OWNER, source_id, is_working=body.is_working),
    )


@router.get("/files/{model_file_id}/picture", response_class=Response)
def get_picture(
    session: SessionDep,
    model_file_id: UUID,
    small: bool = False,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """A JPG, PNG or WebP of the model, drawn anew. Any other file is a 404."""
    return picture(session, model_file_id, small=small, if_none_match=if_none_match)
