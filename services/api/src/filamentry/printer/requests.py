"""From the shapes of the routes to what the services take."""

from sqlalchemy.orm import Session

from filamentry.core.errors import InvalidInputError
from filamentry.printer import photos
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState, OwnerResult
from filamentry.printer.models import Attempt
from filamentry.printer.results import RESULT_OF_STATE, STATE_OF_RESULT
from filamentry.printer.saved_form import Confirmation, ContentResult, Photo, PrintTimes
from filamentry.printer.schemas import ConfirmRequest, LogAttemptRequest, PhotoChoice, ResultFields
from filamentry.spools.contracts import UsageLine

_LOGGED_STATES = {
    "started": AttemptState.RUNNING,
    "finished": AttemptState.SUCCEEDED,
    "failed": AttemptState.FAILED,
}


def confirmation_of(session: Session, attempt: Attempt, request: ConfirmRequest) -> Confirmation:
    result = request.result

    if result is None and request.outcome is not None:
        result = RESULT_OF_STATE[AttemptState(request.outcome)]

    times = request.times

    return Confirmation(
        result=result,
        lines=_lines(request),
        contents=_contents(request),
        notes=request.notes,
        photo=_photo(session, request.photo, attempt),
        elapsed_s=request.elapsed_s,
        times=None if times is None else PrintTimes(times.started_at, times.ended_at),
        corrects=request.corrects,
    )


def new_attempt_of(session: Session, request: LogAttemptRequest) -> NewAttempt:
    has_result = request.result is not None

    if has_result == (request.status is not None):
        raise InvalidInputError(
            "Choose how it went, or that it's still printing.", code="choose_result"
        )

    if request.result is not None:
        state = STATE_OF_RESULT[OwnerResult(request.result)]
    else:
        state = _LOGGED_STATES[request.status or "finished"]

    form = None

    # A print that waits for confirmation has no answers yet.
    if has_result or (state is AttemptState.RUNNING and request.lines):
        form = Confirmation(
            result=request.result,
            lines=_lines(request),
            contents=_contents(request),
            photo=_photo(session, request.photo),
        )

    return NewAttempt(
        state=state,
        name=request.name,
        plate_id=request.plate_id,
        revision_id=request.revision_id,
        copies=request.copies,
        printer_id=request.printer_id,
        started_at=request.started_at,
        ended_at=request.ended_at,
        planned_run_id=request.planned_run_id,
        notes=request.notes,
        form=form,
        imported=request.imported,
        history_grams=request.history_grams,
        allow_running_start_skew=False,
    )


def _lines(request: ResultFields) -> tuple[UsageLine, ...] | None:
    if request.lines is None:
        return None

    return tuple(UsageLine(**line.model_dump()) for line in request.lines)


def _contents(request: ResultFields) -> tuple[ContentResult, ...]:
    return tuple(ContentResult(**item.model_dump()) for item in request.contents)


def _photo(
    session: Session, choice: PhotoChoice | None, attempt: Attempt | None = None
) -> Photo | None:
    if choice is None:
        return None

    if choice.use_camera_picture:
        # A print that is being logged was never seen by the camera.
        return photos.from_camera(session, attempt)

    if choice.upload_id is None:
        return None

    return photos.take_loose(session, choice.upload_id)
