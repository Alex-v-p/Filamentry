"""What other modules know but don't export from their ``service`` yet.

Each function belongs in the ``service`` of the module that it reads from, and moves there with the
next change of that module. Until then this is the only file of storage that reaches further than
``contracts`` and ``service``.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from filamentry.ai.models import (
    DetectionReport,
    DetectionSample,
    SavedPicture,
    TrialFrame,
    TrialPicture,
)
from filamentry.alerts.models import AlertPicture
from filamentry.core.jobs import Job, JobStatus, request_cancel
from filamentry.core.signals import SignalState
from filamentry.imports import service as imports
from filamentry.imports.models import WatchedFolder
from filamentry.imports.views import watched_status
from filamentry.imports.watched_disk import FolderState
from filamentry.imports.watched_preview import request_scan
from filamentry.imports.watched_subfolders import SubfolderState
from filamentry.library import storage as library_files
from filamentry.library.contracts import DerivativeKind, FileRole
from filamentry.library.models import Derivative, FileFacts, Model, ModelFile, StoredFile
from filamentry.library.originals import REMOVE_JOB
from filamentry.printer import connection, signals
from filamentry.printer import service as printers
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import ConnectionProblem
from filamentry.printer.models import Attempt

# --- library ------------------------------------------------------------------------------------


def original_files(session: Session) -> list[tuple[str, int]]:
    """The hash and size of every original in the library."""
    rows = session.execute(
        select(StoredFile.sha256, StoredFile.size_bytes).order_by(StoredFile.sha256)
    )

    return [(sha256, size_bytes) for sha256, size_bytes in rows]


def has_nonempty_originals(session: Session) -> bool:
    nonempty = select(StoredFile.id).where(StoredFile.size_bytes > 0)

    return session.scalar(select(nonempty.exists())) is True


def count_originals(session: Session, *, until: datetime | None = None) -> int:
    counted = select(func.count()).select_from(StoredFile)

    if until is not None:
        counted = counted.where(StoredFile.created_at <= until)

    return session.execute(counted).scalar_one()


def count_own_models(session: Session, *, since: datetime | None = None) -> int:
    """Models that the owner added, archived ones too. Samples don't count."""
    counted = select(func.count()).select_from(Model).where(Model.is_demo.is_(False))

    if since is not None:
        counted = counted.where(Model.created_at > since)

    return session.execute(counted).scalar_one()


def stop_removing_originals(session: Session) -> None:
    """Cancels the removals that were still waiting. Their files stay on the disk."""
    waiting = session.scalars(
        select(Job.id).where(
            Job.kind == REMOVE_JOB, Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING])
        )
    ).all()

    for job_id in waiting:
        request_cancel(session, job_id)


def forget_lost_previews(session: Session) -> list[tuple[UUID, str]]:
    """Forgets derived files that are gone from the disk. Returns the files to draw again."""
    drawn = session.execute(
        select(Derivative.stored_file_id, Derivative.path).where(
            Derivative.kind.in_([DerivativeKind.THUMBNAIL, DerivativeKind.PREVIEW_MESH])
        )
    ).all()
    lost = {
        stored_file_id
        for stored_file_id, path in drawn
        if not library_files.derived_path(path).is_file()
    }

    if not lost:
        return []

    for derivative in session.scalars(
        select(Derivative).where(Derivative.stored_file_id.in_(lost))
    ):
        session.delete(derivative)

    session.flush()

    # A file can be in a model and in an open import; one drawing is enough for both.
    names = {**dict(imports.names_to_draw(session, lost)), **dict(_names_of(session, lost))}

    return list(names.items())


def _names_of(session: Session, stored_file_ids: set[UUID]) -> list[tuple[UUID, str]]:
    names = session.execute(
        select(ModelFile.stored_file_id, func.min(ModelFile.display_name))
        .where(ModelFile.stored_file_id.in_(stored_file_ids))
        .group_by(ModelFile.stored_file_id)
        .order_by(ModelFile.stored_file_id)
    )

    return [(stored_file_id, name) for stored_file_id, name in names]


def files_never_drawn(session: Session, added_before: datetime) -> list[tuple[UUID, str]]:
    """Readable model files without a word about a picture, as after a time without room."""
    was_drawn = select(Derivative.id).where(Derivative.stored_file_id == ModelFile.stored_file_id)
    names = session.execute(
        select(ModelFile.stored_file_id, func.min(ModelFile.display_name))
        .outerjoin(FileFacts, FileFacts.stored_file_id == ModelFile.stored_file_id)
        .where(
            or_(
                ModelFile.role == FileRole.IMAGE,
                and_(
                    ModelFile.role == FileRole.MODEL,
                    FileFacts.stored_file_id.is_not(None),
                    FileFacts.problem.is_(None),
                ),
            ),
            ModelFile.created_at < added_before,
            ~was_drawn.exists(),
        )
        .group_by(ModelFile.stored_file_id)
    )

    return [(stored_file_id, name) for stored_file_id, name in names]


# --- ai -----------------------------------------------------------------------------------------


def alert_and_trial_pictures(session: Session) -> set[str]:
    """Paths below the folder for pictures, with those that the owner had saved for a trial. Looks
    that no alert uses are left out."""
    in_alerts = {
        sample_id
        for sample_ids in session.scalars(select(DetectionReport.sample_ids))
        for sample_id in sample_ids
    }
    evidence = session.execute(
        select(DetectionSample.id, DetectionSample.evidence_path).where(
            DetectionSample.evidence_path.is_not(None)
        )
    )
    of_alerts = {path for sample_id, path in evidence if path and str(sample_id) in in_alerts}

    kept = select(AlertPicture.path).where(AlertPicture.gone_at.is_(None))
    in_trials = select(TrialPicture.path).where(TrialPicture.path.is_not(None))

    return (
        of_alerts
        | set(session.scalars(kept))
        | set(session.scalars(select(TrialFrame.path)))
        | {path for path in session.scalars(in_trials) if path}
        | set(session.scalars(select(SavedPicture.path)))
    )


# --- printer ------------------------------------------------------------------------------------


def last_pictures_of_prints(session: Session) -> set[str]:
    """Paths below the folder for pictures (``printer/kept_pictures.py``)."""
    kept = session.execute(
        select(Attempt.id, Attempt.kept_picture_name).where(Attempt.kept_picture_name.is_not(None))
    )

    return {f"prints/{attempt_id}/{name}" for attempt_id, name in kept}


@dataclass(frozen=True)
class PrinterLink:
    """The connection to the followed printer, apart from what it prints."""

    is_paused: bool
    paused_until: datetime | None
    # None: it never gave a status.
    last_status_at: datetime | None
    has_fresh_status: bool
    has_no_free_connection: bool


def printer_link(session: Session) -> PrinterLink | None:
    """None: the printer is off, or was never looked at."""
    printer = printers.followed_printer(session, printers.source_state(session).kind)

    if printer is None:
        return None

    status = signals.read_signal(
        printer, "status", signals.printer_now(printer), get_printer_settings(), supported=True
    )

    return PrinterLink(
        is_paused=printer.paused,
        paused_until=printer.paused_until if printer.paused else None,
        last_status_at=signals.last_received_at(printer, "status"),
        has_fresh_status=status.state is SignalState.FRESH,
        has_no_free_connection=printer.last_problem == ConnectionProblem.NO_FREE_CONNECTION,
    )


def look_at_printer_now(session: Session) -> None:
    """The app's own next look comes right away; no second connection is made. Not while paused."""
    printer = printers.followed_printer(session, printers.source_state(session).kind)

    if printer is not None and not printer.paused:
        connection.look_now(session, printer.id)


# --- imports ------------------------------------------------------------------------------------


def offline_folders(session: Session) -> list[tuple[str, datetime | None]]:
    """The watched folders, or the shares in them, that can't be reached, and since when."""
    chosen = imports.offline_folders(session)
    # The whole location as one folder: it rests once a folder in it is chosen.
    folder = session.get(WatchedFolder, 1)

    # A folder that was never read isn't in use.
    if folder is None or folder.last_successful_scan_at is None:
        return chosen

    status = watched_status(session)

    if status.state is FolderState.UNAVAILABLE:
        return [*chosen, (status.name, status.state_since)]

    # A share on another disk can be read, so that one isn't offline: it asks a question.
    return chosen + [
        (subfolder.path, subfolder.state_since)
        for subfolder in status.subfolders
        if subfolder.state is not SubfolderState.OTHER_DISK
    ]


def scan_folders_now(session: Session) -> None:
    request_scan(session)
