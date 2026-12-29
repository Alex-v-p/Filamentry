"""One error format: RFC 9457 ``application/problem+json`` with a stable ``code``."""

import errno
import logging
import re
import threading
from collections.abc import Mapping, Sequence
from typing import Any, Literal, Never, Self

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as NoFreeConnectionError
from sqlalchemy.orm.exc import StaleDataError
from starlette.exceptions import HTTPException

from filamentry.core.correlation import HEADER, SCOPE_KEY, correlation, current_correlation_id
from filamentry.core.outages import is_database_outage

logger = logging.getLogger(__name__)

PROBLEM_MEDIA_TYPE = "application/problem+json"

# Mistakes on these routes are never stored: their fields are passwords and setup codes.
SIGN_IN_ROUTES = "/api/v1/auth/"

# https://www.postgresql.org/docs/current/errcodes-appendix.html
DATABASE_DISK_FULL = "53100"
NO_ROOM = {errno.ENOSPC, errno.EDQUOT}

# Set when the database refused to write because its disk is full. Storage shows it and clears it
# again; it is only what this process saw.
database_disk_is_full = threading.Event()

# Pydantic quotes what was typed in these messages, sometimes a single character of it.
QUOTING_MISTAKES = {"union_tag_invalid", "uuid_parsing"}
# Messages that code writes itself. They may quote a value with a unit glued to it, such as "100g".
FREE_TEXT_MISTAKES = {"value_error", "assertion_error"}
# Shorter values, such as "1", are also part of ordinary messages.
SHORTEST_QUOTE = 3


class Issue(BaseModel):
    code: str
    field: str | None = None
    row_id: str | None = None
    message: str
    kind: Literal["error", "warning"] = "error"
    action: str | None = None
    token: str | None = None


class FieldProblem(BaseModel):
    field: str
    message: str


class Problem(BaseModel):
    """What every failed request returns. ``detail`` is a sentence the owner can act on.

    ``about_key`` is true when this answer settles the request's ``Idempotency-Key``: nothing was
    saved under it and nothing ever will be. False means that the answer proves nothing about an
    earlier try with the key, so the page looks it up.
    """

    type: str = "about:blank"
    title: str
    status: int
    code: str
    detail: str
    correlation_id: str | None = None
    about_key: bool = False
    errors: list[FieldProblem] = []
    context: dict[str, Any] = Field(
        default_factory=dict,
        json_schema_extra={
            "properties": {"issues": {"type": "array", "items": Issue.model_json_schema()}}
        },
    )

    @model_validator(mode="after")
    def bridge_field_errors(self) -> Self:
        """Old clients read errors, new clients also get row identities and recovery actions."""
        issues = [Issue.model_validate(item) for item in self.context.get("issues", [])]
        for issue in issues:
            if issue.field and issue.kind == "error":
                error = FieldProblem(field=issue.field, message=issue.message)
                if error not in self.errors:
                    self.errors.append(error)

        known = {(issue.field, issue.message) for issue in issues}
        issues.extend(
            Issue(code=self.code, field=error.field, message=error.message)
            for error in self.errors
            if (error.field, error.message) not in known
        )
        if issues:
            self.context["issues"] = [issue.model_dump(mode="json") for issue in issues]
        return self


class DomainError(Exception):
    """Base for expected failures. Services raise these; routes never build error responses."""

    status = 400
    code = "invalid_request"
    title = "The request could not be processed"

    def __init__(
        self,
        detail: str,
        *,
        code: str | None = None,
        errors: Sequence[FieldProblem] = (),
        issues: Sequence[Issue] = (),
        context: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.code = code or type(self).code
        self.errors = list(errors)
        self.context = dict(context or {})
        if issues:
            self.context["issues"] = [issue.model_dump(mode="json") for issue in issues]


class NotBuiltYetError(DomainError):
    status = 501
    code = "not_built_yet"
    title = "Not built yet"


def not_built_yet() -> Never:
    raise NotBuiltYetError("This feature is not built yet. Nothing was changed.")


class NotFoundError(DomainError):
    status = 404
    code = "not_found"
    title = "Not found"


class ConflictError(DomainError):
    status = 409
    code = "conflict"
    title = "This conflicts with the current state"


class ChangedElsewhereError(ConflictError):
    code = "changed_elsewhere"

    def __init__(self, current_version: int | None = None) -> None:
        super().__init__(
            "This was changed on another device in the meantime. Reload and try again.",
            context={"current_version": current_version},
        )


class DiskFullError(ConflictError):
    """A refusal like any other: nothing was stored, and the page shows ``detail``."""

    code = "disk_full"
    title = "The disk is full"

    def __init__(self) -> None:
        super().__init__("The disk is full. Free some space first.")


class InvalidInputError(DomainError):
    status = 422
    code = "invalid_input"
    title = "Some values are not valid"


class NotSignedInError(DomainError):
    status = 401
    code = "not_signed_in"
    title = "Sign in first"


class ForbiddenError(DomainError):
    status = 403
    code = "forbidden"
    title = "Not allowed"


class TooManyRequestsError(DomainError):
    status = 429
    code = "too_many_requests"
    title = "Too many attempts"


class PayloadTooLargeError(DomainError):
    status = 413
    code = "too_large"
    title = "Too large"


class ServiceUnavailableError(DomainError):
    status = 503
    code = "unavailable"
    title = "Not available right now"


class FilesUnreachableError(OSError):
    """The storage of the original files is missing or can't be written, whatever the file is.

    Like a full disk it says nothing about one file, so it is no ``DomainError``: the watched folder
    then tries the file again later instead of leaving it out for good.
    """


def is_database_disk_full(error: BaseException) -> bool:
    return (
        isinstance(error, DBAPIError)
        and getattr(error.orig, "sqlstate", None) == DATABASE_DISK_FULL
    )


# Documented on every route, so the generated client knows the error shape.
PROBLEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    "default": {"model": Problem, "description": "Any failure"},
}


def problem_response(problem: Problem, headers: Mapping[str, str] | None = None) -> JSONResponse:
    return JSONResponse(
        problem.model_dump(mode="json"),
        status_code=problem.status,
        media_type=PROBLEM_MEDIA_TYPE,
        headers=dict(headers or {}),
    )


def _refuse(request: Request, problem: Problem) -> JSONResponse:
    """Answers with a refusal, and keeps it with the key of the request, when it has one.

    It may write to the database, so the handlers that call this are not ``async``: they run in a
    thread.
    """
    # Set by core.idempotency, after the session check.
    remember_refusal = getattr(request.state, "remember_refusal", None)

    if remember_refusal is not None:
        problem.about_key = remember_refusal(problem)

    return problem_response(problem)


def _handle_domain_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, DomainError)  # noqa: S101 - registered for this type only

    return _refuse(
        request,
        Problem(
            title=error.title,
            status=error.status,
            code=error.code,
            detail=error.detail,
            correlation_id=current_correlation_id(),
            errors=error.errors,
            context=error.context,
        ),
    )


def _message_without_value(mistake: Mapping[str, Any]) -> str:
    """The message is stored and shown again later, so it never repeats what was typed."""
    message = str(mistake["msg"])
    typed = mistake.get("input")
    quoted = str(typed) if isinstance(typed, str | int | float) else ""
    repeats_value = len(quoted) >= SHORTEST_QUOTE and quoted in message

    # In a rule of Pydantic only a whole word or number is a quote: 100 is not part of "1000".
    if repeats_value and mistake["type"] not in FREE_TEXT_MISTAKES:
        repeats_value = re.search(rf"(?<!\w){re.escape(quoted)}(?!\w)", message) is not None

    if repeats_value or mistake["type"] in QUOTING_MISTAKES:
        return "This value is not valid"

    return message


def _handle_validation_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, RequestValidationError)  # noqa: S101 - registered for this type only

    # The submitted value is left out on purpose: it may be a password.
    errors = [
        FieldProblem(
            field=".".join(str(part) for part in item["loc"] if part != "body"),
            message=_message_without_value(item),
        )
        for item in error.errors()
    ]

    problem = Problem(
        title=InvalidInputError.title,
        status=422,
        code=InvalidInputError.code,
        detail="Check the highlighted values and try again.",
        correlation_id=current_correlation_id(),
        errors=errors,
    )

    if request.url.path.startswith(SIGN_IN_ROUTES):
        return problem_response(problem)

    return _refuse(request, problem)


async def _handle_http_exception(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, HTTPException)  # noqa: S101 - registered for this type only

    # An upload is written to a temporary file while the request is read, and FastAPI turns
    # every failure there into "There was an error parsing the body".
    cause = error.__cause__

    if isinstance(cause, OSError) and cause.errno in NO_ROOM:
        logger.error("No room for the temporary file of an upload")

        return _handle_domain_error(request, DiskFullError())

    # Raised by the router only. ``not_found`` is for a record that is gone: a page may then say
    # that it was deleted, which an address that this version doesn't know never means.
    codes = {404: "unknown_route", 405: "method_not_allowed"}

    return problem_response(
        Problem(
            title=str(error.detail),
            status=error.status_code,
            code=codes.get(error.status_code, "http_error"),
            detail=str(error.detail),
            correlation_id=current_correlation_id(),
        ),
        headers=error.headers,
    )


def _handle_simultaneous_edit(request: Request, _: Exception) -> JSONResponse:
    """Two edits of one version at the same moment: the later one loses, like any stale edit."""
    return _handle_domain_error(request, ChangedElsewhereError())


def _handle_database_error(request: Request, error: Exception) -> JSONResponse:
    """The database is away, or has no room. An outage during the commit ends as a 500."""
    if is_database_disk_full(error):
        logger.error("The disk of the database is full")
        database_disk_is_full.set()

        return _handle_domain_error(request, DiskFullError())

    if not is_database_outage(error):
        raise error

    # Without the traceback: every request fails like this until the database is back.
    logger.error("The database is not reachable (%s)", type(error).__name__)

    return problem_response(
        Problem(
            title=ServiceUnavailableError.title,
            status=503,
            code="database_unavailable",
            detail="The database is not ready. Try again in a moment.",
            correlation_id=current_correlation_id(),
        )
    )


def _handle_file_error(request: Request, error: Exception) -> JSONResponse:
    """A full or missing disk is something the owner can act on. Every other one is a mistake."""
    if isinstance(error, FilesUnreachableError):
        logger.error("The storage of the original files can't be reached")

        return _handle_domain_error(
            request,
            ServiceUnavailableError(
                "Your files can't be reached. Nothing was deleted.", code="files_unreachable"
            ),
        )

    if not isinstance(error, OSError) or error.errno not in NO_ROOM:
        raise error

    logger.error("A disk for files is full")

    return _handle_domain_error(request, DiskFullError())


async def _handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
    """Says nothing about what was saved: the error may have come after the commit."""
    # Starlette calls this outside the correlation middleware, so the ID is set again here.
    with correlation(request.scope.get(SCOPE_KEY)) as correlation_id:
        logger.error("Unhandled error", exc_info=error)

    return problem_response(
        Problem(
            title="Something went wrong",
            status=500,
            code="internal_error",
            detail="Something went wrong on the server. Try again.",
            correlation_id=correlation_id,
        ),
        headers={HEADER: correlation_id},
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _handle_domain_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(HTTPException, _handle_http_exception)
    app.add_exception_handler(StaleDataError, _handle_simultaneous_edit)
    app.add_exception_handler(DBAPIError, _handle_database_error)
    app.add_exception_handler(NoFreeConnectionError, _handle_database_error)
    app.add_exception_handler(OSError, _handle_file_error)
    app.add_exception_handler(Exception, _handle_unexpected_error)
