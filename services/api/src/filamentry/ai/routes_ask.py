"""Questions, their answers, and the changes to the library that AI proposes.

The text of a question and its answer are kept for 30 days, but the stored result and fingerprint of
a save are never deleted. So the save of a question stores at most the ID of its run and its
fingerprint leaves the question out, and the answers of all these requests are read afresh.
"""

from uuid import UUID

from fastapi import APIRouter

from filamentry.ai import ask, library_changes
from filamentry.ai.schemas_ask import (
    AcceptChangeRequest,
    AskedQuestion,
    ChangePanelRequest,
    LibraryChangeOut,
    QuestionRequest,
    StartedQuestion,
    UndoneChange,
)
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import ConflictError
from filamentry.core.idempotency import KEY_REUSED, IdempotencyKey, change_once, run_once

router = APIRouter()


@router.post("/questions")
def ask_question_about(
    body: QuestionRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> AskedQuestion:
    started = run_once(
        session,
        scope="ai.question",
        key=key,
        # Even a hash of a short question could be guessed.
        request=body.model_dump(mode="json", exclude={"question"}),
        result_type=StartedQuestion,
        operation=lambda: ask.ask(
            session,
            body.question,
            subject=body.subject,
            is_chosen=body.is_chosen,
            replaces_run_id=body.replaces_run_id,
            actor=actor,
        ),
    )
    asked = ask.result_of(session, started.run_id)

    # What the fingerprint would have found.
    if asked.question is not None and asked.question != body.question:
        raise ConflictError(
            "This request key was already used for a different change.", code=KEY_REUSED
        )

    return asked


@router.get("/questions/{run_id}")
def get_question(run_id: UUID, session: SessionDep) -> AskedQuestion:
    """Asked for every second while it is made; later the same answer again, without a new run."""
    return ask.result_of(session, run_id)


@router.post("/questions/{run_id}/cancel")
def cancel_question(
    run_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> AskedQuestion:
    change_once(
        session,
        scope=f"ai.cancel_question:{run_id}",
        key=key,
        request={},
        operation=lambda: ask.cancel(session, actor, run_id),
    )

    return ask.result_of(session, run_id)


# ── A proposed change. Only ``accept`` changes the library ──────────────────────────────────────
@router.get("/changes/{change_id}")
def get_library_change(change_id: UUID, session: SessionDep) -> LibraryChangeOut:
    return ask.change_of(session, change_id)


@router.post("/changes/{change_id}/accept")
def accept_library_change(
    change_id: UUID,
    body: AcceptChangeRequest,
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
) -> LibraryChangeOut:
    change_once(
        session,
        scope=f"ai.accept_change:{change_id}",
        key=key,
        request=body,
        operation=lambda: library_changes.accept(session, actor, change_id, body, key),
    )

    return ask.change_of(session, change_id)


@router.post("/changes/{change_id}/turn-down")
def turn_down_library_change(
    change_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> LibraryChangeOut:
    change_once(
        session,
        scope=f"ai.turn_down_change:{change_id}",
        key=key,
        request={},
        operation=lambda: library_changes.turn_down(session, actor, change_id),
    )

    return ask.change_of(session, change_id)


@router.post("/changes/{change_id}/undo")
def undo_library_change(
    change_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> UndoneChange:
    """Takes back only what it added and nobody changed since."""
    change_once(
        session,
        scope=f"ai.undo_change:{change_id}",
        key=key,
        request={},
        operation=lambda: library_changes.undo(session, actor, change_id),
    )

    return library_changes.undone_view(session, change_id)


@router.post("/changes/{change_id}/panels/open")
def open_change_panel(
    change_id: UUID,
    body: ChangePanelRequest,
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
) -> LibraryChangeOut:
    change_once(
        session,
        scope=f"ai.open_change_panel:{change_id}",
        key=key,
        request=body,
        operation=lambda: library_changes.open_panel(session, change_id, body.panel_id),
    )

    return ask.change_of(session, change_id)


@router.post("/changes/{change_id}/panels/close")
def close_change_panel(
    change_id: UUID,
    body: ChangePanelRequest,
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
) -> LibraryChangeOut:
    """Closing the last open panel ends a change that nobody decided about."""
    change_once(
        session,
        scope=f"ai.close_change_panel:{change_id}",
        key=key,
        request=body,
        operation=lambda: library_changes.close_panel(session, change_id, body.panel_id),
    )

    return ask.change_of(session, change_id)
