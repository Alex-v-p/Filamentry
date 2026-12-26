"""Turning records and plates into what the routes return."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.core.quantities import format_decimal
from filamentry.core.signals import Provenance
from filamentry.imports import plates, queries, service, watched
from filamentry.imports.attaching import QuestionKind
from filamentry.imports.contracts import ImportStatus, PlateRequirement
from filamentry.imports.matching import project_candidates
from filamentry.imports.models import (
    Estimate,
    ImportRecord,
    Plate,
    WatchedFile,
    WatchedFolder,
    WatchedSubfolder,
)
from filamentry.imports.parsing.types import ParsedFile
from filamentry.imports.schemas import (
    ChannelOut,
    EstimateOut,
    FoundOut,
    ImportOut,
    ModelPlatesOut,
    ParseProblemOut,
    PlateOut,
    ProjectCandidateOut,
    QuestionOut,
    TotalsOut,
    WatchedOut,
    WatchedSubfolderOut,
)
from filamentry.imports.values import channel_from_json, total_of
from filamentry.imports.watched_disk import FolderState
from filamentry.imports.watched_states import FileState
from filamentry.imports.watched_subfolders import LOST_STATES, SubfolderState


def import_out(session: Session, record: ImportRecord) -> ImportOut:
    parsed = ParsedFile.model_validate(record.found) if record.found else None

    return ImportOut(
        id=record.id,
        version=record.version,
        batch_id=record.batch_id,
        source=record.source,
        file_name=record.file_name,
        size_bytes=record.size_bytes,
        role=record.role,
        status=ImportStatus(record.status),
        model_id=record.model_id,
        revision_id=record.revision_id,
        duplicate_of_id=record.duplicate_of_id,
        project_id=record.project_id,
        parts_not_in_file=[UUID(part_id) for part_id in record.parts_not_in_file or []],
        reason_code=record.reason_code,
        reason=record.reason,
        found=None if parsed is None else _found(parsed),
        question=_question(session, record, parsed),
        created_at=record.created_at,
        finished_at=record.finished_at,
    )


def _found(parsed: ParsedFile) -> FoundOut:
    # A plate that this file only lists, without a slice or figures, is "not in this file".
    grams = [total_of(plate.total_grams, plate.channels) for plate in parsed.plates]  # type: ignore[arg-type]
    durations = [plate.duration_s for plate in parsed.plates]

    return FoundOut(
        kind=parsed.kind,
        plates=len(parsed.plates),
        known_grams=sum((value for value in grams if value is not None), Decimal(0)),
        plates_without_grams=sum(value is None for value in grams),
        known_duration_s=sum(value or 0 for value in durations),
        plates_without_duration=sum(value is None for value in durations),
        problems=[ParseProblemOut.model_validate(problem) for problem in parsed.problems],
        metadata=parsed.metadata,
    )


def _question(
    session: Session, record: ImportRecord, parsed: ParsedFile | None
) -> QuestionOut | None:
    if record.question is None:
        return None

    question = QuestionOut.model_validate(record.question)

    # Candidates are worked out when asked, so a project that was read later is offered too.
    if question.kind is QuestionKind.BELONGS_TO and parsed is not None:
        batch_projects = session.scalars(
            select(ImportRecord.project_id).where(
                ImportRecord.batch_id == record.batch_id, ImportRecord.project_id.is_not(None)
            )
        )
        candidates = project_candidates(
            session,
            parsed,
            record.file_name,
            model_id=question.model_id,
            batch_project_ids=[project_id for project_id in batch_projects if project_id],
        )
        # The project whose shape matched when the question was asked stays the best guess.
        candidates.sort(key=lambda candidate: candidate.project_id != question.project_id)
        question.candidates = [ProjectCandidateOut.model_validate(c) for c in candidates]

    return question


def plate_out(session: Session, requirement: PlateRequirement) -> PlateOut:
    version = session.scalars(select(Plate.version).where(Plate.id == requirement.plate_id)).one()
    fields = {
        name: getattr(requirement, name)
        for name in PlateOut.model_fields
        if name not in ("version", "nozzle_mm")
    }
    nozzle = requirement.nozzle_mm

    return PlateOut.model_validate(
        {
            **fields,
            "version": version,
            "nozzle_mm": None if nozzle is None else format_decimal(nozzle),
        },
        from_attributes=True,
    )


def one_plate(session: Session, plate_id: UUID) -> PlateOut:
    return plate_out(session, service.plate_requirements(session, [plate_id])[plate_id])


def model_plates(session: Session, model_id: UUID) -> ModelPlatesOut:
    requirements = service.plates_for_model(session, model_id)

    return ModelPlatesOut(
        plates=[plate_out(session, requirement) for requirement in requirements],
        totals=TotalsOut.model_validate(queries.totals_of(requirements)),
    )


def estimates_of(session: Session, plate_id: UUID) -> list[EstimateOut]:
    current = plates.current_estimate(session, plate_id)
    rows = session.scalars(
        select(Estimate).where(Estimate.plate_id == plate_id).order_by(Estimate.id.desc())
    )
    results = []

    for row in rows:
        channels = [channel_from_json(data) for data in row.channels]
        results.append(
            EstimateOut(
                id=row.id,
                source=Provenance(row.source),
                channels=[ChannelOut.model_validate(channel) for channel in channels],
                total_grams=total_of(row.total_grams, channels),
                duration_s=row.duration_s,
                conflicts=row.conflicts,
                accepted=row.accepted_at is not None,
                current=current is not None and current.id == row.id,
                replaced=row.superseded_by_id is not None,
                stale_reason=row.stale_reason,
                created_at=row.created_at,
            )
        )

    return results


def _waiting_subfolders(
    session: Session, folder: WatchedFolder | None
) -> list[WatchedSubfolderOut]:
    """Only the outer one of shares inside each other, by name."""
    if folder is None or folder.state in (FolderState.UNAVAILABLE, FolderState.OTHER_DISK):
        return []

    waiting = select(WatchedSubfolder).where(WatchedSubfolder.state.in_(LOST_STATES))
    shown: list[WatchedSubfolder] = []

    for record in session.scalars(waiting.order_by(WatchedSubfolder.path)):
        if not record.path.startswith(tuple(one.path for one in shown)):
            shown.append(record)

    return [
        WatchedSubfolderOut(
            path=record.path.rstrip("/"),
            state=SubfolderState(record.state),
            state_since=record.reason_since,
            question_id=record.question_id,
        )
        for record in shown
    ]


def watched_status(session: Session) -> WatchedOut:
    folder = session.get(WatchedFolder, 1)
    proposed = session.scalar(
        select(func.count()).select_from(WatchedFile).where(WatchedFile.state == FileState.PROPOSED)
    )
    missing = session.scalars(
        select(WatchedFile.path)
        .where(WatchedFile.missing_since.is_not(None))
        .order_by(WatchedFile.path)
    )
    unreadable = session.execute(
        select(WatchedFile.path, WatchedFile.note)
        .where(WatchedFile.state == FileState.SKIPPED)
        .order_by(WatchedFile.path)
    )
    duplicates = session.scalars(
        select(WatchedFile.path)
        .where(WatchedFile.state == FileState.DUPLICATE)
        .order_by(WatchedFile.path)
    )

    return WatchedOut(
        name=watched.folder_name(),
        state=FolderState(folder.state) if folder else FolderState.NOT_SCANNED,
        state_since=folder.state_since if folder else None,
        disk_question_id=folder.disk_question_id if folder else None,
        subfolders=_waiting_subfolders(session, folder),
        last_scan_at=folder.last_scan_at if folder else None,
        last_successful_scan_at=folder.last_successful_scan_at if folder else None,
        preview_accepted_at=folder.preview_accepted_at if folder else None,
        proposed_files=proposed or 0,
        missing_files=list(missing),
        duplicate_files=list(duplicates),
        skipped=[
            *(folder.skipped if folder else []),
            *(f"{path} ({note})" for path, note in unreadable),
        ],
    )
