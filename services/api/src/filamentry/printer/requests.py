"""From the shapes of the routes to what the services take."""

from dataclasses import asdict, replace

from sqlalchemy.orm import Session

from filamentry.core.errors import InvalidInputError
from filamentry.core.plan_port import plan
from filamentry.core.quick_contracts import ResultPatch
from filamentry.core.quick_contracts import UsageLine as Edit
from filamentry.core.signals import Provenance
from filamentry.core.text import visible_text
from filamentry.printer import photos, print_entries, print_times, results
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.completion import QuickConfirmation
from filamentry.printer.contracts import AttemptState, OwnerResult
from filamentry.printer.models import Attempt
from filamentry.printer.results import RESULT_OF_STATE, STATE_OF_RESULT
from filamentry.printer.saved_form import (
    Confirmation,
    ContentResult,
    Photo,
    PrintTimes,
    saved_form,
    waiting_form,
)
from filamentry.printer.schemas import (
    MAX_LINES,
    ConfirmRequest,
    LogAttemptRequest,
    PhotoChoice,
    ResultFields,
)
from filamentry.spools import service as spools
from filamentry.spools.contracts import UsageLine

_LOGGED_STATES = {
    "started": AttemptState.RUNNING,
    "finished": AttemptState.SUCCEEDED,
    "failed": AttemptState.FAILED,
}


def confirmation_of(
    session: Session,
    attempt: Attempt,
    request: ConfirmRequest,
    *,
    preview_tokens: list[str] | None = None,
) -> Confirmation:
    result = request.result

    if result is None and request.outcome is not None:
        result = RESULT_OF_STATE[AttemptState(request.outcome)]

    # A legacy replacement must be complete. Quick patches can leave counts open.
    if not request.patch and result is OwnerResult.PARTLY_GOOD:
        parts = request.contents or []
        if not any(row.good for row in parts) or not any(row.failed for row in parts):
            raise InvalidInputError("Choose which parts are good.", code="choose_parts")

    times = request.times
    entered = None if times is None else PrintTimes(times.started_at, times.ended_at)
    if (
        request.patch
        and result is not None
        and attempt.state == AttemptState.RUNNING
        and results.is_by_hand(attempt)
        and entered is None
    ):
        entered = print_times.finished_now(session, attempt)

    lines = _lines(request)
    contents = _contents(request)
    notes = request.notes
    corrects = request.corrects

    if request.patch:
        previous = saved_form(session, attempt, editable=True)
        if "result" in request.model_fields_set and result is None:
            result = OwnerResult.UNKNOWN
        if "notes" in request.model_fields_set and notes is None:
            notes = ""
        inherited = previous.lines if previous else None
        if attempt.waiting_result:
            from_waiting = waiting_form(attempt)
            inherited = from_waiting.lines if from_waiting else inherited
        elif attempt.usage_confirmed and inherited:
            # The display copy omits the holder, split and slot evidence.
            inherited = spools.usage_lines(session, attempt.id, ResultPatch())
        if (
            result is OwnerResult.FAILED
            and previous
            and previous.result is OwnerResult.GOOD
            and inherited
        ):
            # A full-plate estimate no longer describes a failed print. The version was
            # checked under the print lock. Correct the existing settlement exactly once.
            reopened = tuple(
                replace(line, grams=None, provenance=Provenance.MANUAL, waste_missing=False)
                if line.grams is not None
                and line.provenance not in (Provenance.MANUAL, Provenance.MEASURED)
                else line
                for line in inherited
            )
            if reopened != inherited:
                inherited = reopened
                if "lines" not in request.model_fields_set:
                    lines = reopened
                    if corrects is None:
                        corrects = attempt.settlement_number
        if "lines" in request.model_fields_set:
            if inherited:
                lines = _patch_lines(request, inherited)
            if result is None:
                # A weighing or a correction cannot assert that a printer report was good.
                result = previous.result if previous and previous.result else OwnerResult.UNKNOWN
        if "contents" in request.model_fields_set:
            before = previous.contents if previous and previous.result == result else ()
            if result is None:
                result = previous.result if previous and previous.result else OwnerResult.UNKNOWN
                before = previous.contents if previous else ()
            contents = _patch_parts(request, before)
        if (
            result is None
            and notes is None
            and request.name is None
            and times is None
            and request.photo is None
            and request.elapsed_s is None
        ):
            raise InvalidInputError("Change the result, grams or another detail first.")

    answer = Confirmation(
        name=request.name,
        result=result,
        lines=lines,
        contents=contents,
        notes=notes,
        photo=_photo(session, request.photo, attempt),
        elapsed_s=request.elapsed_s,
        times=entered,
        corrects=corrects,
        patch=request.patch,
        result_given="result" in request.model_fields_set or request.outcome is not None,
    )

    if not request.patch:
        return answer

    return QuickConfirmation(
        **vars(answer),
        request=ResultPatch.model_validate(request.model_dump(exclude_unset=True)),
        prepared_lines=True,
        preview_tokens=preview_tokens,
    )


def new_attempt_of(
    session: Session, request: LogAttemptRequest, *, preview_tokens: list[str] | None = None
) -> NewAttempt:
    has_result = request.result is not None

    if has_result == (request.status is not None):
        raise InvalidInputError(
            "Choose how it went, or that it's still printing.", code="choose_result"
        )

    # "finished" and "failed" are legacy placeholders awaiting a separate confirmation.
    # An anonymous quick log instead carries a result (including unknown) or a real start.
    if (
        request.status in ("finished", "failed")
        and not (request.plate_id or request.revision_id or request.model_id)
        and not visible_text(request.name)
    ):
        raise InvalidInputError("Give the print a name or save a result.", code="name_missing")

    if request.result is not None:
        state = STATE_OF_RESULT[OwnerResult(request.result)]
    else:
        state = _LOGGED_STATES[request.status or "finished"]

    form = None

    # A print that waits for confirmation has no answers yet.
    if has_result and "lines" not in request.model_fields_set:
        # Legacy logs without filament leave the use open. A run record asks for
        # defaults explicitly in attempts._save_form.
        form = Confirmation(
            patch=True,
            result=request.result,
            contents=_contents(request),
            photo=_photo(session, request.photo),
        )
    elif has_result or (state is AttemptState.RUNNING and request.lines):
        form = QuickConfirmation(
            request=ResultPatch.model_validate(request.model_dump(exclude_unset=True)),
            prepared_lines=True,
            preview_tokens=preview_tokens,
            patch=True,
            result=request.result,
            lines=_lines(request),
            contents=_contents(request),
            photo=_photo(session, request.photo),
        )

    plate_id = request.plate_id
    if request.planned_run_id is not None and plate_id is None:
        plate_id = plan().plate_for_run(session, request.planned_run_id)
        # A named, already ended legacy log may only have a loose run reference.
        legacy = request.status in ("finished", "failed") and visible_text(request.name)
        if plate_id is None and not legacy:
            raise InvalidInputError("This plate is no longer in the queue.")

    return NewAttempt(
        state=state,
        name=request.name,
        model_id=request.model_id,
        outside_plan=request.outside_plan,
        basis=request.basis,
        plate_id=plate_id,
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
    )


def _lines(request: ResultFields) -> tuple[UsageLine, ...] | None:
    if request.lines is None and not (
        isinstance(request, ConfirmRequest)
        and request.patch
        and "lines" in request.model_fields_set
    ):
        return None

    if not request.lines:
        if isinstance(request, ConfirmRequest) and not request.patch:
            raise InvalidInputError("Add a filament line or leave the usage unchanged.")
        return (UsageLine(None, None, None, Provenance.MANUAL),)

    ids = [line.line_id for line in request.lines if line.line_id is not None]
    if len(set(ids)) != len(ids):
        raise InvalidInputError("This filament line appears twice.", code="duplicate_line")

    return tuple(print_entries.entered(line.model_dump(exclude={"add"})) for line in request.lines)


def _patch_lines(request: ConfirmRequest, previous: tuple[UsageLine, ...]) -> tuple[UsageLine, ...]:
    """An identified row is an edit even when every field of it is present."""
    if not request.lines:
        return tuple(
            replace(
                line,
                grams=None,
                after_weigh_in_g=None,
                weigh_in_id=None,
                part_after_unknown=False,
                provenance=Provenance.MANUAL,
                waste_missing=False,
            )
            for line in previous
        )

    lines = list(previous)
    edited: set[int] = set()
    for change in request.lines:
        fields = change.model_dump(exclude_unset=True, exclude={"add"})
        matches = [
            i
            for i, line in enumerate(previous)
            if (
                getattr(line, "line_id", None) == change.line_id
                if change.line_id is not None
                else all(
                    getattr(line, key) == fields[key]
                    for key in ("spool_id", "channel")
                    if key in fields
                )
            )
        ]
        if not matches and {"spool_id", "channel", "grams"} <= fields.keys():
            # A form can give a legacy line its first ID. It must not debit that spool twice.
            matches = [
                i
                for i, line in enumerate(previous)
                if change.spool_id is not None
                and (line.spool_id, line.channel) == (change.spool_id, change.channel)
            ]
            if not matches:
                if len(lines) >= MAX_LINES:
                    raise InvalidInputError(f"Use at most {MAX_LINES} filament lines.")
                if (
                    change.line_id
                    and not change.add
                    and not all(
                        one.line_id and any(edit.line_id == one.line_id for edit in request.lines)
                        for one in previous
                    )
                ):
                    raise InvalidInputError(
                        "This line changed. Check the original spool before adding another.",
                        code="duplicate_line",
                    )
                lines.append(print_entries.entered(change.model_dump(exclude={"add"})))
                continue
        if len(matches) != 1 or matches[0] in edited:
            raise InvalidInputError("Choose which filament line to change.", code="duplicate_line")

        index = matches[0]
        edited.add(index)
        updated = spools.edit_line(previous[index], Edit.model_validate(fields), patch=True)
        lines[index] = replace(updated, line_id=change.line_id or updated.line_id)

    return tuple(lines)


def _patch_parts(
    request: ConfirmRequest, previous: tuple[ContentResult, ...]
) -> tuple[ContentResult, ...]:
    if not request.contents:
        return tuple(ContentResult(part.revision_id, None, None, part.fit) for part in previous)

    parts = {part.revision_id: part for part in previous}
    if len({part.revision_id for part in request.contents}) != len(request.contents):
        raise InvalidInputError("The same part is listed twice.", code="duplicate_part")

    for part in request.contents:
        old = parts.get(part.revision_id)
        fields = part.model_dump(exclude_unset=old is not None)
        parts[part.revision_id] = ContentResult(**((asdict(old) if old else {}) | fields))

    return tuple(parts.values())


def _contents(request: ResultFields) -> tuple[ContentResult, ...]:
    return tuple(ContentResult(**item.model_dump()) for item in request.contents or ())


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
