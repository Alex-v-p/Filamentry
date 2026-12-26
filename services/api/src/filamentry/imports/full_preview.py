"""The preview of a stored file, in its light and its full version.

The light version is made when the file is read. The full one, with every triangle, is made by a
job on the parsing lane the first time it is asked for, and only when the light one left triangles
out. Both are derived files: they can be made again from the original.
"""

import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any, cast
from uuid import UUID

from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.correlation import current_correlation_id
from filamentry.core.database import unit_of_work
from filamentry.core.errors import NotFoundError, Problem, problem_response
from filamentry.core.jobs import (
    Job,
    JobCancelled,
    JobContext,
    JobReleased,
    JobStatus,
    enqueue,
    is_lost_run,
)
from filamentry.core.settings import get_settings
from filamentry.imports.models import ImportRecord
from filamentry.imports.parsing import preview, reader
from filamentry.imports.parsing.types import ParseLimits, ParseRefused
from filamentry.imports.pipeline import PICTURES_JOB
from filamentry.library import service as library
from filamentry.library.contracts import DerivativeKind

logger = logging.getLogger(__name__)

FULL_PREVIEW_JOB = "imports.full_preview"
# Stopgap until ``DerivativeKind`` has ``PREVIEW_FULL``; the column is plain text.
FULL_PREVIEW_KIND = cast("DerivativeKind", "preview_full")
MAX_ATTEMPTS = 2
# How long a failure counts that may not be the fault of the file.
RETRY_AFTER = timedelta(hours=1)

# Refusals that can also come from a full disk, a busy PC or an original that is away for a while.
_DOUBTFUL_REFUSALS = ("reader_crashed", "took_too_long", "out_of_memory")

_NOT_READY = "preview_not_ready"
_FAILED = "preview_failed"


class PreviewVersion(StrEnum):
    LIGHT = "light"
    FULL = "full"


@dataclass(frozen=True)
class MeshFacts:
    """None: not known before the file is made."""

    triangles: int | None
    size_bytes: int | None


@dataclass(frozen=True)
class PreviewFacts:
    """``full`` equals ``light`` when the light preview has every triangle."""

    light: MeshFacts | None
    full: MeshFacts | None
    hole_count: int | None


def kind_to_serve(
    session: Session, stored_file_id: UUID, version: PreviewVersion
) -> DerivativeKind | Response:
    """Which derived file answers the request; the route sends it as the library sends previews.

    Asking for a full version that isn't there queues it. The "not ready" answer is then returned
    instead of raised, so that the request's transaction keeps the job.
    """
    light = library.get_derivative(session, stored_file_id, DerivativeKind.PREVIEW_MESH)

    if version is PreviewVersion.LIGHT or light is None or not _is_simplified(light.details):
        return DerivativeKind.PREVIEW_MESH

    full = library.get_derivative(session, stored_file_id, FULL_PREVIEW_KIND)

    if full is not None and _failure_counts(full.details, full.updated_at, light.updated_at):
        raise NotFoundError(
            "No full preview could be made of this file.",
            code=_FAILED,
            context=_since(full.updated_at),
        )

    # A file that is gone, for example after a restore without derived files, is made again.
    if _derived_path(session, stored_file_id, FULL_PREVIEW_KIND) is not None:
        return FULL_PREVIEW_KIND

    return _not_ready(_queued_since(session, stored_file_id))


@contextmanager
def telling_since(session: Session, stored_file_id: UUID) -> Iterator[None]:
    """Adds to "no preview yet" and "no preview" since when the file is waited for."""
    try:
        yield
    except NotFoundError as error:
        since = _reading_since(session, stored_file_id)

        if error.code not in (_NOT_READY, _FAILED) or error.context or since is None:
            raise

        raise NotFoundError(error.detail, code=error.code, context=_since(since)) from None


def preview_facts(session: Session, stored_file_id: UUID) -> PreviewFacts:
    light_path = _derived_path(session, stored_file_id, DerivativeKind.PREVIEW_MESH)

    if light_path is None:
        return PreviewFacts(None, None, None)

    light_file = library.get_derivative(session, stored_file_id, DerivativeKind.PREVIEW_MESH)
    light = _facts_of(light_path)
    holes = preview.hole_count(light_path)

    if light_file is None or not _is_simplified(light_file.details):
        return PreviewFacts(light, light, holes)

    full_path = _derived_path(session, stored_file_id, FULL_PREVIEW_KIND)

    if full_path is not None:
        return PreviewFacts(light, _facts_of(full_path), holes)

    return PreviewFacts(light, MeshFacts(_original_triangles(session, stored_file_id), None), holes)


def full_preview_job(context: JobContext, payload: dict[str, Any]) -> None:
    stored_file_id = UUID(payload["stored_file_id"])

    try:
        _make(context, stored_file_id, payload["file_name"])
    except JobCancelled, JobReleased:
        raise
    except ParseRefused as refusal:
        is_doubtful = refusal.code in _DOUBTFUL_REFUSALS

        if is_doubtful and context.attempt < MAX_ATTEMPTS:
            raise

        _record_failure(context, stored_file_id, refusal.code, may_pass=is_doubtful)
    except Exception as error:
        if is_lost_run(error) or context.attempt < MAX_ATTEMPTS:
            raise

        logger.exception("No full preview of stored file %s", stored_file_id)
        _record_failure(context, stored_file_id, "unexpected_error", may_pass=True)


def _make(context: JobContext, stored_file_id: UUID, file_name: str) -> None:
    with unit_of_work(context.session_factory) as session:
        source = library.stored_file_path(session, stored_file_id)

    # Its own folder, so that the reader's ``preview.glb`` leaves the light one alone.
    folder = f"imports/full-{stored_file_id}"
    output_dir = get_settings().derived_dir / folder
    limits = ParseLimits(
        max_file_bytes=get_settings().max_upload_bytes,
        # Nothing the reader accepts has more, so nothing is left out.
        max_preview_triangles=ParseLimits().max_placed_triangles,
    )
    parsed = reader.read_file(
        source, file_name, output_dir, limits, while_waiting=context.report_progress
    )
    context.checkpoint()

    if parsed.preview_file is None:
        # The reader leaves the preview out for any problem, also for a full disk.
        _record_failure(context, stored_file_id, "no_preview", may_pass=True)
        return

    if parsed.preview_simplified:
        _record_failure(context, stored_file_id, "too_many_triangles", may_pass=False)
        return

    _record(context, stored_file_id, f"{folder}/{parsed.preview_file}", {"failed": False})


def _record_failure(
    context: JobContext, stored_file_id: UUID, reason: str, *, may_pass: bool
) -> None:
    """So that nobody waits for a file that will not come."""
    details = {"failed": True, "reason": reason, "may_pass": may_pass}
    _record(context, stored_file_id, f"imports/full-{stored_file_id}/none", details)


def _record(context: JobContext, stored_file_id: UUID, path: str, details: dict[str, Any]) -> None:
    with unit_of_work(context.session_factory) as session:
        library.record_derivative(
            session, stored_file_id, FULL_PREVIEW_KIND, path, "model/gltf-binary", details
        )


def _is_simplified(light_details: Mapping[str, Any]) -> bool:
    return light_details.get("simplified") is True


def _failure_counts(
    details: Mapping[str, Any], tried_at: datetime, light_made_at: datetime
) -> bool:
    """False when the full version didn't fail, or when it is worth trying again."""
    if not details.get("failed"):
        return False

    # The file was read again since then, and that went well.
    if light_made_at > tried_at:
        return False

    return not details.get("may_pass") or utc_now() - tried_at < RETRY_AFTER


def _queued_since(session: Session, stored_file_id: UUID) -> datetime:
    """Queues the job unless it is waiting or running already, and says since when."""
    key = f"{FULL_PREVIEW_JOB}:{stored_file_id}"
    active = (JobStatus.QUEUED, JobStatus.RUNNING)
    since = session.scalar(
        select(Job.created_at)
        .where(Job.dedupe_key == key, Job.status.in_(active))
        .order_by(Job.created_at)
        .limit(1)
    )

    if since is not None:
        return since

    record = _latest_record(session, stored_file_id)
    payload = {
        "stored_file_id": str(stored_file_id),
        # The name decides how a shape without one is called; the contents decide the format.
        "file_name": record.file_name if record else "model",
    }
    job_id = enqueue(session, FULL_PREVIEW_JOB, payload, dedupe_key=key, max_attempts=MAX_ATTEMPTS)

    return session.get_one(Job, job_id).created_at


def _not_ready(since: datetime) -> Response:
    return problem_response(
        Problem(
            title=NotFoundError.title,
            status=NotFoundError.status,
            code=_NOT_READY,
            detail="The full preview is not ready yet.",
            correlation_id=current_correlation_id(),
            context=_since(since),
        )
    )


def _since(moment: datetime) -> dict[str, str]:
    return {"since": moment.isoformat()}


def _latest_record(session: Session, stored_file_id: UUID) -> ImportRecord | None:
    return session.scalar(
        select(ImportRecord)
        .where(ImportRecord.stored_file_id == stored_file_id)
        .order_by(ImportRecord.created_at.desc())
        .limit(1)
    )


def _reading_since(session: Session, stored_file_id: UUID) -> datetime | None:
    """When the read that makes the light preview was asked for; None when nothing says so."""
    record = _latest_record(session, stored_file_id)

    if record and record.job_id and (job := session.get(Job, record.job_id)):
        return job.created_at

    # A sample file has no import; only its pictures were asked for.
    return session.scalar(
        select(Job.created_at)
        .where(Job.dedupe_key == f"{PICTURES_JOB}:{stored_file_id}")
        .order_by(Job.created_at.desc())
        .limit(1)
    )


def _derived_path(session: Session, stored_file_id: UUID, kind: DerivativeKind) -> Path | None:
    derivative = library.get_derivative(session, stored_file_id, kind)

    if derivative is None:
        return None

    path = get_settings().derived_dir / derivative.path

    return path if path.is_file() else None


def _facts_of(path: Path) -> MeshFacts:
    return MeshFacts(preview.triangle_count(path), path.stat().st_size)


def _original_triangles(session: Session, stored_file_id: UUID) -> int | None:
    """From what the read of the file found; None when no import of it says."""
    record = _latest_record(session, stored_file_id)
    geometry = (record.found or {}).get("geometry") if record else None

    return geometry.get("triangle_count") if geometry else None
