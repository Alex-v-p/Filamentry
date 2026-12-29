"""Routes about what to print: the draft, projects, pieces, fit checks and adding models."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import select

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.pagination import Limit, Offset
from filamentry.planner import add_models, draft, fit_checks
from filamentry.planner.builds import (
    adding,
    editing,
    listing,
    older_pieces,
    pieces,
    progress,
    revisions,
    stored,
)
from filamentry.planner.models import ProjectRow, QueueRow
from filamentry.planner.schemas_builds import (
    AddModelsFilter,
    AddModelsRequest,
    DraftDiscarded,
    DraftUpdate,
    DraftView,
    EditView,
    FitAnswers,
    FitSaved,
    FitView,
    ModelsAdded,
    ModelsToAdd,
    NewProject,
    OlderPiecesView,
    PieceMove,
    PiecesChanged,
    PiecesFailed,
    ProgressChanged,
    ProgressView,
    ProjectFilter,
    ProjectSort,
    ProjectsView,
    RevisionAnswer,
)

router = APIRouter(prefix="/planner", tags=["planner"])

SearchText = Annotated[str, Query(max_length=200)]


# --- Older pieces ---------------------------------------------------------------------------------


@router.get("/models/{model_id}/printed-before")
def get_older_pieces(
    session: SessionDep,
    model_id: UUID,
    sets: Annotated[int, Query(ge=1, le=99)] = 1,
    part: Annotated[list[UUID] | None, Query(max_length=200)] = None,
    is_another_one: bool = False,
) -> OlderPiecesView:
    """Earlier pieces for a queued model, or a proposed build with the given part choices."""
    if part is None and not is_another_one and sets == 1:
        current = session.scalar(
            select(ProjectRow.id)
            .join(QueueRow, QueueRow.id == ProjectRow.id)
            .where(ProjectRow.model_id == model_id, ProjectRow.state == stored.OPEN)
            .order_by(ProjectRow.created_at.desc(), ProjectRow.id.desc())
        )
        if current:
            return OlderPiecesView(questions=older_pieces.open_questions(session, current))


    new = NewProject(
        model_id=model_id,
        sets=sets,
        parts=adding.every_part(session, model_id, part),
        is_another_one=is_another_one,
    )

    return adding.questions_for(session, new)


# --- The draft ------------------------------------------------------------------------------------


@router.get("/draft")
def get_draft(session: SessionDep) -> DraftView:
    return draft.read_draft(session)


@router.patch("/draft")
def change_draft(session: SessionDep, key: IdempotencyKey, request: DraftUpdate) -> DraftView:
    """Stores these changes at once. The accepted plan stays as it is."""
    return run_once(
        session,
        scope="planner.draft.change",
        key=key,
        request=request,
        result_type=DraftView,
        operation=lambda: draft.change_draft(session, request.changes),
    )


@router.post("/draft/discard")
def discard_draft(session: SessionDep, key: IdempotencyKey) -> DraftDiscarded:
    return run_once(
        session,
        scope="planner.draft.discard",
        key=key,
        request={},
        result_type=DraftDiscarded,
        operation=lambda: draft.discard_draft(session, OWNER),
    )


@router.get("/edit")
def get_edit_page(session: SessionDep) -> EditView:
    """ "What to print": every open project as it is with the draft."""
    return editing.read_edit_page(session)


# --- Projects -------------------------------------------------------------------------------------


@router.get("/projects")
def list_projects(
    session: SessionDep,
    show: ProjectFilter = ProjectFilter.OPEN,
    sort: ProjectSort = ProjectSort.NEXT_PRINT,
    limit: Limit = 24,
    offset: Offset = 0,
) -> ProjectsView:
    return listing.list_projects(session, shown=show, sort=sort, limit=limit, offset=offset)


@router.post("/projects", status_code=201)
def add_projects(
    session: SessionDep, key: IdempotencyKey, request: AddModelsRequest
) -> ModelsAdded:
    """Adds all the chosen models, or none. Nothing is reserved."""
    return run_once(
        session,
        scope="planner.projects.add",
        key=key,
        request=request,
        result_type=ModelsAdded,
        operation=lambda: adding.add_projects(session, OWNER, request.models),
    )


@router.get("/projects/{project_id}/progress")
def get_progress(session: SessionDep, project_id: UUID) -> ProgressView:
    return ProgressView.of(progress.progress_of(session, project_id))


@router.post("/projects/{project_id}/revisions/{revision_id}")
def answer_revision(
    session: SessionDep,
    key: IdempotencyKey,
    project_id: UUID,
    revision_id: UUID,
    request: RevisionAnswer,
) -> ProgressChanged:
    """Whether pieces of this revision count in this project, or are printed again."""
    return run_once(
        session,
        scope=f"planner.projects.revision:{project_id}:{revision_id}",
        key=key,
        request=request,
        result_type=ProgressChanged,
        operation=lambda: revisions.set_counts(
            session,
            OWNER,
            project_id,
            revision_id,
            counts=request.counts,
            may_be_printed=request.may_be_printed,
        ),
    )


# --- Pieces ---------------------------------------------------------------------------------------


@router.post("/pieces/move")
def move_pieces(session: SessionDep, key: IdempotencyKey, request: PieceMove) -> PiecesChanged:
    """Counts a printed spare for another project."""
    return run_once(
        session,
        scope="planner.pieces.move",
        key=key,
        request=request,
        result_type=PiecesChanged,
        operation=lambda: pieces.move_spare(session, OWNER, request),
    )


@router.post("/pieces/failed")
def mark_pieces_failed(
    session: SessionDep, key: IdempotencyKey, request: PiecesFailed
) -> PiecesChanged:
    """Good pieces that turn out not to work."""
    return run_once(
        session,
        scope="planner.pieces.failed",
        key=key,
        request=request,
        result_type=PiecesChanged,
        operation=lambda: pieces.mark_failed(session, OWNER, request),
    )


# --- Fit checks -----------------------------------------------------------------------------------


@router.get("/fit")
def get_fit_checks(session: SessionDep, plate: UUID | None = None) -> FitView:
    """The check that this plate belongs to, else the oldest open one."""
    return fit_checks.open_checks(session, plate)


@router.post("/fit")
def save_fit_answers(session: SessionDep, key: IdempotencyKey, request: FitAnswers) -> FitSaved:
    """ "Save the answer only". Accepting the plan with it is ``/plan/accept-change``."""
    return run_once(
        session,
        scope="planner.fit",
        key=key,
        request=request,
        result_type=FitSaved,
        operation=lambda: fit_checks.save_answers(session, OWNER, request),
    )


# --- Adding models --------------------------------------------------------------------------------


@router.get("/add/models")
def list_models_to_add(
    session: SessionDep,
    q: SearchText = "",
    chosen: Annotated[AddModelsFilter, Query(alias="filter")] = AddModelsFilter.ALL,
    limit: Limit = 24,
    offset: Offset = 0,
) -> ModelsToAdd:
    return add_models.models_to_add(session, search=q, chosen=chosen, limit=limit, offset=offset)
