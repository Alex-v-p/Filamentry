"""The detection trial: pictures of the owner or the sample set, labels, runs and mistakes."""

from hashlib import sha256
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, Response, UploadFile
from fastapi.responses import FileResponse

from filamentry.ai import (
    pictures,
    trial_mistakes,
    trial_page,
    trial_pictures,
    trial_runs,
    trial_sample,
    trials,
)
from filamentry.ai.answers import MAX_DURATION_S
from filamentry.ai.contracts import DetectionKind, Sensitivity
from filamentry.ai.models import Trial
from filamentry.ai.schemas_trials import (
    AddedPictures,
    ChangedPictures,
    FromAlertRequest,
    FromSavedPrintRequest,
    LabelsRequest,
    MistakeSort,
    NewTrialRequest,
    PictureIds,
    PictureView,
    TrialCreate,
    TrialMistakes,
    TrialOut,
    TrialPage,
    TrialPictureOut,
    TrialRunOut,
    UploadedPicture,
)
from filamentry.ai.trial_intake import MAX_PICTURE_BYTES
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import NotFoundError
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.core.pagination import Limit, Offset, Page

router = APIRouter()


# ── The trial ───────────────────────────────────────────────────────────────────────────────────
@router.get("/trial")
def get_trial_page(session: SessionDep) -> TrialPage:
    """The trial with a result and the new one beside it, with all three sensitivities."""
    return trial_page.page(session)


@router.post("/trial", status_code=201)
def start_new_trial(
    body: NewTrialRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> TrialPage:
    return run_once(
        session,
        scope="ai.new_trial",
        key=key,
        request=body,
        result_type=TrialPage,
        operation=lambda: trial_page.start_new(session, body.kind),
    )


@router.delete("/trial/{trial_id}")
def remove_trial(
    trial_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> TrialPage:
    """Its pictures and result go for good. Detection stays as it is."""
    return run_once(
        session,
        scope=f"ai.remove_trial:{trial_id}",
        key=key,
        request={},
        result_type=TrialPage,
        operation=lambda: trial_page.delete(session, actor, trial_id),
    )


@router.get("/trial/{trial_id}/mistakes")
def list_trial_mistakes(
    trial_id: UUID,
    sensitivity: Sensitivity,
    session: SessionDep,
    show: MistakeSort | None = None,
    limit: Limit = 24,
    offset: Offset = 0,
) -> TrialMistakes:
    return trial_mistakes.listed(session, trial_id, sensitivity, show, limit=limit, offset=offset)


# ── Its pictures. Every way in goes through one gate, which looks at where a picture came from ───
@router.post("/uploads/trials/{trial_id}/pictures")
def upload_trial_picture(
    trial_id: UUID,
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    file: Annotated[UploadFile, File()],
    upload_id: Annotated[UUID | None, Form()] = None,
) -> UploadedPicture:
    """One file. A picture that isn't used is an answer too, with its reason. Files that were chosen
    together have the same ``upload_id``: the history has one line for them."""
    data = file.file.read(MAX_PICTURE_BYTES + 1)

    return run_once(
        session,
        scope=f"ai.trial_picture:{trial_id}",
        key=key,
        request={"sha256": sha256(data).hexdigest(), "upload_id": upload_id},
        result_type=UploadedPicture,
        operation=lambda: trial_pictures.upload(session, trial_id, data, file.filename, upload_id),
    )


@router.post("/trial/{trial_id}/pictures/from-alert")
def add_pictures_of_alert(
    trial_id: UUID,
    body: FromAlertRequest,
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
) -> AddedPictures:
    return run_once(
        session,
        scope=f"ai.trial_from_alert:{trial_id}",
        key=key,
        request=body,
        result_type=AddedPictures,
        operation=lambda: trial_pictures.add_from_alert(session, actor, trial_id, body.alert_id),
    )


@router.post("/trial/{trial_id}/pictures/from-saved-print")
def add_pictures_of_saved_print(
    trial_id: UUID,
    body: FromSavedPrintRequest,
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
) -> AddedPictures:
    return run_once(
        session,
        scope=f"ai.trial_from_saved_print:{trial_id}",
        key=key,
        request=body,
        result_type=AddedPictures,
        operation=lambda: trial_pictures.add_from_saved_print(
            session, actor, trial_id, body.saved_print_id
        ),
    )


@router.get("/trial/{trial_id}/pictures")
def list_trial_pictures(
    trial_id: UUID,
    session: SessionDep,
    show: PictureView = PictureView.ALL,
    limit: Limit = 200,
    offset: Offset = 0,
) -> Page[TrialPictureOut]:
    """In the order of the trial."""
    rows = trial_pictures.listed(session, trial_id, show)

    return Page(items=rows[offset : offset + limit], total=len(rows), limit=limit, offset=offset)


@router.get("/trial/{trial_id}/pictures/{picture_id}/file", response_class=FileResponse)
def get_trial_picture_file(trial_id: UUID, picture_id: UUID, session: SessionDep) -> Response:
    row = trial_pictures.picture(session, trial_id, picture_id)
    headers = {
        "X-Content-Type-Options": "nosniff",
        # Without this a browser may still show the picture after sign-out.
        "Cache-Control": "private, no-store",
    }

    # A sample picture comes with the app.
    if row.path is None:
        data = trial_sample.data_of(row.file_name or "")

        return Response(data, media_type=row.media_type, headers=headers)

    path = pictures.path_of(row.path)

    if not path.is_file():
        raise NotFoundError("This picture is no longer kept.")

    return FileResponse(path, media_type=row.media_type, headers=headers)


@router.put("/trial/{trial_id}/labels")
def label_trial_pictures(
    trial_id: UUID, body: LabelsRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> ChangedPictures:
    return run_once(
        session,
        scope=f"ai.trial_labels:{trial_id}",
        key=key,
        request=body,
        result_type=ChangedPictures,
        operation=lambda: trial_pictures.label(session, trial_id, body),
    )


@router.post("/trial/{trial_id}/pictures/leave-out")
def leave_out_trial_pictures(
    trial_id: UUID, body: PictureIds, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> ChangedPictures:
    return run_once(
        session,
        scope=f"ai.trial_leave_out:{trial_id}",
        key=key,
        request=body,
        result_type=ChangedPictures,
        operation=lambda: trial_pictures.leave_out(session, trial_id, body.picture_ids),
    )


@router.post("/trial/{trial_id}/pictures/remove-new")
def remove_new_trial_pictures(
    trial_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> ChangedPictures:
    """For "Remove all": the pictures that weren't in a run yet. ``put-back`` undoes it."""
    return run_once(
        session,
        scope=f"ai.trial_remove_new:{trial_id}",
        key=key,
        request={},
        result_type=ChangedPictures,
        operation=lambda: trial_pictures.remove_new(session, trial_id),
    )


@router.post("/trial/{trial_id}/pictures/put-back")
def put_back_trial_pictures(
    trial_id: UUID, body: PictureIds, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> ChangedPictures:
    return run_once(
        session,
        scope=f"ai.trial_put_back:{trial_id}",
        key=key,
        request=body,
        result_type=ChangedPictures,
        operation=lambda: trial_pictures.put_back(session, trial_id, body.picture_ids),
    )


@router.post("/trial/{trial_id}/pictures/delete")
def delete_trial_pictures(
    trial_id: UUID, body: PictureIds, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> ChangedPictures:
    """For good, exactly these files."""
    return run_once(
        session,
        scope=f"ai.trial_delete_pictures:{trial_id}",
        key=key,
        request=body,
        result_type=ChangedPictures,
        operation=lambda: trial_pictures.delete(session, trial_id, body.picture_ids),
    )


# ── Its runs. They look at stored pictures only ─────────────────────────────────────────────────
@router.post("/trial/{trial_id}/run")
def run_trial_again(
    trial_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> TrialRunOut:
    """Refused with a ``TrialBlock`` as its code."""
    return run_once(
        session,
        scope=f"ai.trial_run:{trial_id}",
        key=key,
        request={},
        result_type=TrialRunOut,
        operation=lambda: trial_runs.start(session, actor, trial_id),
    )


@router.post("/trial/{trial_id}/run/cancel")
def cancel_trial_run(
    trial_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> TrialRunOut:
    return run_once(
        session,
        scope=f"ai.trial_cancel:{trial_id}",
        key=key,
        request={},
        result_type=TrialRunOut,
        operation=lambda: trial_runs.cancel(session, actor, trial_id),
    )


@router.post("/trial/{trial_id}/run/continue")
def continue_trial_run(
    trial_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> TrialRunOut:
    return run_once(
        session,
        scope=f"ai.trial_continue:{trial_id}",
        key=key,
        request={},
        result_type=TrialRunOut,
        operation=lambda: trial_runs.go_on(session, trial_id),
    )


# ── The older routes, until the ones above take over ────────────────────────────────────────────
def _trial_out(session: SessionDep, trial: Trial) -> TrialOut:
    out = TrialOut.model_validate(trial)

    return out.model_copy(update={"frame_count": trials.frame_count(session, trial.id)})


@router.post("/trials", status_code=201)
def create_trial(body: TrialCreate, session: SessionDep, key: IdempotencyKey) -> TrialOut:
    return run_once(
        session,
        scope="ai.trials",
        key=key,
        request=body,
        result_type=TrialOut,
        operation=lambda: _trial_out(
            session,
            trials.create(
                session,
                body.name,
                body.interval_s,
                body.sensitivity,
                body.persistence_s,
            ),
        ),
    )


@router.get("/trials")
def list_trials(session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> Page[TrialOut]:
    rows, total = trials.list_trials(session, limit, offset)
    items = [_trial_out(session, row) for row in rows]

    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/trials/{trial_id}")
def get_trial(trial_id: UUID, session: SessionDep) -> TrialOut:
    return _trial_out(session, trials.get(session, trial_id))


@router.post("/uploads/trials/{trial_id}/frames")
def add_trial_frame(
    trial_id: UUID,
    session: SessionDep,
    key: IdempotencyKey,
    file: Annotated[UploadFile, File()],
    offset_s: Annotated[int, Form(ge=0, le=MAX_DURATION_S)],
    expected: Annotated[DetectionKind | None, Form()] = None,
) -> TrialOut:
    """One labelled frame; ``expected`` is left out for a fine one."""
    data = file.file.read(trials.MAX_FRAME_BYTES + 1)
    change_once(
        session,
        scope=f"ai.trial_frame:{trial_id}",
        key=key,
        request={"offset_s": offset_s, "expected": expected, "sha256": sha256(data).hexdigest()},
        operation=lambda: trials.add_frame(session, trial_id, offset_s, expected, data),
    )
    session.flush()

    return _trial_out(session, trials.get(session, trial_id))


@router.post("/trials/{trial_id}/run")
def run_trial(
    trial_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> TrialOut:
    return run_once(
        session,
        scope=f"ai.run_trial:{trial_id}",
        key=key,
        request={},
        result_type=TrialOut,
        operation=lambda: _trial_out(session, trials.start(session, actor, trial_id)),
    )


@router.delete("/trials/{trial_id}", status_code=204)
def delete_trial(trial_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey) -> None:
    change_once(
        session,
        scope=f"ai.delete_trial:{trial_id}",
        key=key,
        request={},
        operation=lambda: trials.delete(session, actor, trial_id),
    )
