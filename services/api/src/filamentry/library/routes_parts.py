"""Routes for parts, their revisions and fit verdicts."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.library import service, views
from filamentry.library.contracts import FitNote, NewPart, NewRevision
from filamentry.library.revisions import local_today
from filamentry.library.schemas import (
    Comparison,
    Done,
    FitCreate,
    PartCreate,
    PartMerge,
    PartOrder,
    PartSplit,
    PartUpdate,
    PreferredState,
    RevisionCreate,
    RevisionUpdate,
)

router = APIRouter()


@router.post("/models/{model_id}/parts", status_code=201)
def add_part(session: SessionDep, model_id: UUID, body: PartCreate, key: IdempotencyKey) -> Done:
    def operation() -> Done:
        new = NewPart(model_id=model_id, **body.model_dump())

        return Done(id=service.add_part(session, OWNER, new))

    return run_once(
        session,
        scope=f"library.add_part:{model_id}",
        key=key,
        request=body,
        result_type=Done,
        operation=operation,
    )


@router.put("/models/{model_id}/parts/order")
def reorder_parts(
    session: SessionDep, model_id: UUID, body: PartOrder, key: IdempotencyKey
) -> Done:
    change_once(
        session,
        scope=f"library.reorder_parts:{model_id}",
        key=key,
        request=body,
        operation=lambda: service.reorder_parts(session, OWNER, model_id, body.part_ids),
    )

    return Done(id=model_id)


@router.patch("/parts/{part_id}")
def update_part(session: SessionDep, part_id: UUID, body: PartUpdate, key: IdempotencyKey) -> Done:
    change_once(
        session,
        scope=f"library.update_part:{part_id}",
        key=key,
        request=body,
        operation=lambda: service.update_part(session, OWNER, part_id, **body.model_dump()),
    )

    return Done(id=part_id)


@router.post("/parts/{part_id}/merge")
def merge_parts(session: SessionDep, part_id: UUID, body: PartMerge, key: IdempotencyKey) -> Done:
    change_once(
        session,
        scope=f"library.merge_parts:{part_id}",
        key=key,
        request=body,
        operation=lambda: service.merge_parts(session, OWNER, part_id, body.into_part_id),
    )

    return Done(id=body.into_part_id)


@router.post("/parts/{part_id}/split", status_code=201)
def split_part(session: SessionDep, part_id: UUID, body: PartSplit, key: IdempotencyKey) -> Done:
    def operation() -> Done:
        new_part_id = service.split_part(
            session, OWNER, part_id, body.revision_ids, body.name, body.first_part_name
        )

        return Done(id=new_part_id)

    return run_once(
        session,
        scope=f"library.split_part:{part_id}",
        key=key,
        request=body,
        result_type=Done,
        operation=operation,
    )


@router.post("/parts/{part_id}/revisions", status_code=201)
def add_revision(
    session: SessionDep, part_id: UUID, body: RevisionCreate, key: IdempotencyKey
) -> Done:
    def operation() -> Done:
        new = NewRevision(part_id=part_id, **body.model_dump())

        added = service.add_revision_with_entry(session, OWNER, new)

        return Done(id=added.revision_id, event_id=added.event_id)

    return run_once(
        session,
        scope=f"library.add_revision:{part_id}",
        key=key,
        request=body,
        result_type=Done,
        operation=operation,
    )


@router.patch("/revisions/{revision_id}")
def update_revision(
    session: SessionDep, revision_id: UUID, body: RevisionUpdate, key: IdempotencyKey
) -> Done:
    change_once(
        session,
        scope=f"library.update_revision:{revision_id}",
        key=key,
        request=body,
        operation=lambda: service.save_revision(session, OWNER, revision_id, **body.model_dump()),
    )

    return Done(id=revision_id)


@router.put("/revisions/{revision_id}/preferred")
def set_preferred(
    session: SessionDep, revision_id: UUID, body: PreferredState, key: IdempotencyKey
) -> Done:
    def operation() -> Done:
        event_id = service.set_preferred(session, OWNER, revision_id, body.preferred)

        return Done(id=revision_id, event_id=event_id)

    return run_once(
        session,
        scope=f"library.preferred:{revision_id}",
        key=key,
        request=body,
        result_type=Done,
        operation=operation,
    )


@router.post("/revisions/{revision_id}/fit", status_code=201)
def record_fit(
    session: SessionDep, revision_id: UUID, body: FitCreate, key: IdempotencyKey
) -> Done:
    def operation() -> Done:
        note = FitNote(
            revision_id=revision_id,
            verdict=body.verdict,
            note=body.note,
            noted_on=body.noted_on or local_today(),
            attempt_id=body.attempt_id,
        )

        return Done(id=service.record_fit(session, OWNER, note))

    return run_once(
        session,
        scope=f"library.record_fit:{revision_id}",
        key=key,
        request=body,
        result_type=Done,
        operation=operation,
    )


@router.get("/revisions/{revision_id}/compare/{other_id}")
def compare_revisions(session: SessionDep, revision_id: UUID, other_id: UUID) -> Comparison:
    return views.comparison(session, revision_id, other_id)
