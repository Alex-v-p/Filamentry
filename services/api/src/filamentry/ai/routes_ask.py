"""Questions, their answers, and the changes to the library that AI proposes.

The text of a question and its answer are kept for 30 days, but the stored result of a save is never
deleted. So the saves of a question store at most the ID of its run, and ``_asked_question`` reads
the answer of the request from that run, outside the stored result.
"""

from uuid import UUID

from fastapi import APIRouter

from filamentry.ai import ask
from filamentry.ai.answers import Answer
from filamentry.ai.schemas_ask import (
    AcceptChangeRequest,
    AskedQuestion,
    AskRequest,
    ChangePanelRequest,
    FiltersRequest,
    LibraryChangeOut,
    QuestionRequest,
    StartedQuestion,
    UndoneChange,
)
from filamentry.alerts.contracts import not_built_yet
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once

router = APIRouter()


def _asked_question(session: SessionDep, run_id: UUID) -> AskedQuestion:
    not_built_yet()


@router.post("/questions")
def ask_question_about(
    body: QuestionRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> AskedQuestion:
    started = run_once(
        session,
        scope="ai.question",
        key=key,
        request=body,
        result_type=StartedQuestion,
        operation=not_built_yet,
    )

    return _asked_question(session, started.run_id)


@router.get("/questions/{run_id}")
def get_question(run_id: UUID, session: SessionDep) -> AskedQuestion:
    """Asked for every second while it is made; later the same answer again, without a new run."""
    return _asked_question(session, run_id)


@router.post("/questions/{run_id}/cancel")
def cancel_question(
    run_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> AskedQuestion:
    change_once(
        session,
        scope=f"ai.cancel_question:{run_id}",
        key=key,
        request={},
        operation=not_built_yet,
    )

    return _asked_question(session, run_id)


# ── A proposed change. Only ``accept`` changes the library ──────────────────────────────────────
@router.get("/changes/{change_id}")
def get_library_change(change_id: UUID, session: SessionDep) -> LibraryChangeOut:
    not_built_yet()


@router.post("/changes/{change_id}/accept")
def accept_library_change(
    change_id: UUID,
    body: AcceptChangeRequest,
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
) -> LibraryChangeOut:
    return run_once(
        session,
        scope=f"ai.accept_change:{change_id}",
        key=key,
        request=body,
        result_type=LibraryChangeOut,
        operation=not_built_yet,
    )


@router.post("/changes/{change_id}/turn-down")
def turn_down_library_change(
    change_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> LibraryChangeOut:
    return run_once(
        session,
        scope=f"ai.turn_down_change:{change_id}",
        key=key,
        request={},
        result_type=LibraryChangeOut,
        operation=not_built_yet,
    )


@router.post("/changes/{change_id}/undo")
def undo_library_change(
    change_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> UndoneChange:
    """Takes back only what it added and nobody changed since."""
    return run_once(
        session,
        scope=f"ai.undo_change:{change_id}",
        key=key,
        request={},
        result_type=UndoneChange,
        operation=not_built_yet,
    )


@router.post("/changes/{change_id}/panels/open")
def open_change_panel(
    change_id: UUID,
    body: ChangePanelRequest,
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
) -> LibraryChangeOut:
    return run_once(
        session,
        scope=f"ai.open_change_panel:{change_id}",
        key=key,
        request=body,
        result_type=LibraryChangeOut,
        operation=not_built_yet,
    )


@router.post("/changes/{change_id}/panels/close")
def close_change_panel(
    change_id: UUID,
    body: ChangePanelRequest,
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
) -> LibraryChangeOut:
    """Closing the last open panel ends a change that nobody decided about."""
    return run_once(
        session,
        scope=f"ai.close_change_panel:{change_id}",
        key=key,
        request=body,
        result_type=LibraryChangeOut,
        operation=not_built_yet,
    )


# ── The older routes, until ``/questions`` takes over ───────────────────────────────────────────
@router.post("/ask")
def ask_question(
    body: AskRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> ask.AskResult:
    return run_once(
        session,
        scope="ai.ask",
        key=key,
        request=body,
        result_type=ask.AskResult,
        operation=lambda: ask.ask(session, body.question, body.model_id, actor=actor),
    )


@router.get("/ask/{run_id}")
def get_answer(run_id: UUID, session: SessionDep) -> ask.AskResult:
    return ask.result_of(session, run_id)


@router.post("/ask/filters")
def apply_filters(body: FiltersRequest, session: SessionDep) -> Answer:
    """Runs filters the owner edited. Works without AI."""
    return ask.answer_filters(session, body.library_filter, body.plate_filter)
