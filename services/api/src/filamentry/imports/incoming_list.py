"""All imports: one row per import, a turned-down file included, with counts per status."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, case, func, literal, or_, select, union_all
from sqlalchemy.orm import InstrumentedAttribute, Session, aliased

from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.errors import NotFoundError
from filamentry.imports import belonging, checker, drafts, pairing, receiving, review, views
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.contracts_adding import (
    Device,
    FileRoleHere,
    QuestionCode,
    ShownStatus,
    StatusFilter,
)
from filamentry.imports.known_models import KnownLibrary
from filamentry.imports.models import Estimate, ImportRecord, Plate, TurnedDownFile
from filamentry.imports.parsing.types import FileContainer, ParsedFile, ParsedPlate
from filamentry.imports.schemas_adding import (
    FileOnItsWayOut,
    ImportDraft,
    ImportListOut,
    ImportRowOut,
    QuestionOut,
    ReviewOut,
    StatusCounts,
)
from filamentry.imports.values import plate_key, total_in_file
from filamentry.library.contracts import FileRole


class SourceFilter(StrEnum):
    COMPUTER = "computer"
    PHONE = "phone"
    FOLDER = "folder"  # any watched folder; ``folder_id`` names one


class Within(StrEnum):
    TODAY = "today"
    WEEK = "7d"
    MONTH = "30d"


class ImportSort(StrEnum):
    NEWEST = "newest"
    OLDEST = "oldest"
    NAME = "name"


@dataclass(frozen=True)
class ListFilters:
    source: SourceFilter | None = None
    folder_id: UUID | None = None
    within: Within | None = None
    text: str | None = None
    ids: tuple[UUID, ...] = ()


def list_imports(
    session: Session,
    filters: ListFilters,
    *,
    status: StatusFilter | None,
    sort: ImportSort,
    limit: int,
    offset: int,
) -> ImportListOut:
    rows = union_all(_import_ids(filters), _turned_down_ids(filters)).subquery()
    counted: dict[str, int] = {}

    for name, number in session.execute(select(rows.c.shown, func.count()).group_by(rows.c.shown)):
        counted[name] = number

    order = {
        ImportSort.NEWEST: (rows.c.id.desc(),),
        ImportSort.OLDEST: (rows.c.id,),
        ImportSort.NAME: (func.lower(rows.c.file_name), rows.c.id.desc()),
    }[sort]
    page = select(rows.c.id).order_by(*order).limit(limit).offset(offset)

    if status is not None:
        page = page.where(rows.c.shown == status)

    waiting = session.scalar(
        select(func.count())
        .select_from(ImportRecord)
        .where(ImportRecord.status == ImportStatus.QUEUED, ImportRecord.gone_at.is_(None))
    )

    known = KnownLibrary(session)

    return ImportListOut(
        items=[row_of(session, import_id, known) for import_id in session.scalars(page).all()],
        total=sum(counted.values()) if status is None else counted.get(status, 0),
        limit=limit,
        offset=offset,
        counts=StatusCounts(
            all=sum(counted.values()),
            checking=counted.get(StatusFilter.CHECKING, 0),
            needs_you=counted.get(StatusFilter.NEEDS_YOU, 0),
            added=counted.get(StatusFilter.ADDED, 0),
            turned_down=counted.get(StatusFilter.TURNED_DOWN, 0),
        ),
        waiting=waiting or 0,
        checker_seen_at=checker.seen_at(session),
    )


def _import_ids(filters: ListFilters) -> Select[Any, Any, Any]:
    shown = case(
        (ImportRecord.status.in_(receiving.BEING_READ), literal(StatusFilter.CHECKING.value)),
        # Filed from a watched folder, with a question that is still open.
        (
            and_(ImportRecord.status == ImportStatus.DONE, ImportRecord.question.is_(None)),
            literal(StatusFilter.ADDED.value),
        ),
        else_=literal(StatusFilter.NEEDS_YOU.value),
    )
    partner = aliased(ImportRecord)
    names = or_(
        *_matches(ImportRecord.file_name, filters.text),
        select(partner.id)
        .where(partner.goes_with_id == ImportRecord.id, *_matches(partner.file_name, filters.text))
        .exists(),
    )
    conditions: list[ColumnElement[bool]] = [
        ImportRecord.goes_with_id.is_(None),
        ImportRecord.model_draft_id.is_(None),
        ImportRecord.gone_at.is_(None),
        ImportRecord.status.not_in([ImportStatus.CANCELLED, ImportStatus.DISCARDED]),
    ]

    if filters.text:
        conditions.append(names)

    if filters.source is SourceFilter.FOLDER:
        conditions.append(ImportRecord.source == "watched")
    elif filters.source is not None:
        conditions.append(ImportRecord.device == filters.source.value)

    if filters.folder_id is not None:
        conditions.append(ImportRecord.folder_id == filters.folder_id)

    if filters.within is not None:
        conditions.append(_since(filters.within, ImportRecord.created_at))

    if filters.ids:
        conditions.append(ImportRecord.id.in_(filters.ids))

    return select(
        ImportRecord.id.label("id"),
        ImportRecord.file_name.label("file_name"),
        shown.label("shown"),
    ).where(*conditions)


def _turned_down_ids(filters: ListFilters) -> Select[Any, Any, Any]:
    conditions = [
        TurnedDownFile.gone_at.is_(None),
        *_matches(TurnedDownFile.file_name, filters.text),
    ]

    if filters.source is SourceFilter.FOLDER:
        conditions.append(TurnedDownFile.folder_id.is_not(None))
    elif filters.source is not None:
        conditions.append(TurnedDownFile.device == filters.source.value)

    if filters.folder_id is not None:
        conditions.append(TurnedDownFile.folder_id == filters.folder_id)

    if filters.within is not None:
        conditions.append(_since(filters.within, TurnedDownFile.created_at))

    if filters.ids:
        conditions.append(TurnedDownFile.id.in_(filters.ids))

    return select(
        TurnedDownFile.id.label("id"),
        TurnedDownFile.file_name.label("file_name"),
        literal(StatusFilter.TURNED_DOWN.value).label("shown"),
    ).where(*conditions)


def _matches(column: InstrumentedAttribute[str], text: str | None) -> list[ColumnElement[bool]]:
    """Part of a name, as it was typed: "%" and "_" are no wildcards."""
    return [func.lower(column).contains(text.strip().lower(), autoescape=True)] if text else []


def _since(within: Within, column: InstrumentedAttribute[datetime]) -> ColumnElement[bool]:
    today = (
        utc_now().astimezone(local_timezone()).replace(hour=0, minute=0, second=0, microsecond=0)
    )
    days = {Within.TODAY: 0, Within.WEEK: 6, Within.MONTH: 29}[within]

    return column >= today - timedelta(days=days)


# --- One row --------------------------------------------------------------------------------------


def row_of(session: Session, import_id: UUID, known: KnownLibrary | None = None) -> ImportRowOut:
    record = session.get(ImportRecord, import_id)

    if record is not None:
        return record_row(session, record, question_code(session, record, known))

    turned_down = session.get(TurnedDownFile, import_id)

    if turned_down is None:
        raise NotFoundError("This import does not exist.")

    return _turned_down_row(turned_down)


def record_row(
    session: Session, record: ImportRecord, question: QuestionCode | None
) -> ImportRowOut:
    parsed = pairing.parsed_of(record)
    partners = pairing.goes_with(session, record)

    if parsed is not None and parsed.plates and partners:
        parsed = _with_matched_figures(session, record, parsed, partners)

    return ImportRowOut(
        id=record.id,
        version=record.version,
        status=shown_status(record, question),
        question=question,
        file_name=record.file_name,
        goes_with=[
            FileOnItsWayOut(
                id=one.id,
                file_name=one.file_name,
                size_bytes=one.size_bytes,
                role=one.role,
                status=shown_status(one, None),
            )
            for one in partners
        ],
        size_bytes=record.size_bytes,
        found=None if parsed is None else views.found_out(parsed),
        model_id=record.model_id,
        device=Device(record.device) if record.device else None,
        folder_id=record.folder_id,
        is_demo=record.is_demo,
        reason_code=record.reason_code,
        limit=record.problem_limit,
        measured=record.problem_measured,
        created_at=record.created_at,
        finished_at=record.finished_at,
    )


def _with_matched_figures(
    session: Session, record: ImportRecord, project: ParsedFile, partners: Sequence[ImportRecord]
) -> ParsedFile:
    """Summarise the files in the import, one set of figures per project plate."""
    draft = drafts.draft_in(record.draft)
    answers = {(one.import_id, one.sliced_plate): one for one in draft.files}
    by_plate: dict[str, list[ParsedPlate]] = defaultdict(list)
    saved_gcode = _saved_gcode_matches(session, record, partners)

    for partner in partners:
        if partner.role != FileRole.MODEL or partner.id in draft.left_out_files:
            continue

        sliced = pairing.parsed_of(partner)

        if sliced is None or sliced.container not in (
            FileContainer.GCODE,
            FileContainer.SLICED_3MF,
        ):
            continue

        is_gcode = sliced.container is FileContainer.GCODE
        matched = {} if is_gcode else pairing.matching_plates(project, sliced)

        for plate in sliced.plates:
            number = plate.slicer_plate_id
            answer = answers.get((partner.id, None if is_gcode else number))

            if answer is not None:
                target = answer.plate if answer.role is FileRoleHere.PLATE else None
            elif is_gcode and partner.model_file_id is not None:
                target = saved_gcode.get(partner.model_file_id)
            elif is_gcode and len(project.plates) == 1:
                target = project.plates[0].slicer_plate_id
            else:
                target = matched.get(number)

            if target:
                by_plate[plate_key(target)].append(plate)

    plates = []

    for plate in project.plates:
        candidates = by_plate[plate_key(plate.slicer_plate_id)]
        chosen = plate

        if len(candidates) == 1:
            [sliced_plate] = candidates

            if total_in_file(sliced_plate) is not None or total_in_file(plate) is None:
                chosen = sliced_plate

        plates.append(chosen)

    return project.model_copy(update={"plates": tuple(plates)})


def _saved_gcode_matches(
    session: Session, record: ImportRecord, partners: Sequence[ImportRecord]
) -> dict[UUID, str]:
    """Reuse the plate assignments saved by the review for plain G-code."""
    file_ids = [
        one.model_file_id
        for one in partners
        if one.model_file_id is not None and one.file_name.lower().endswith(".gcode")
    ]

    if record.project_id is None or not file_ids:
        return {}

    rows = session.execute(
        select(Estimate.model_file_id, Plate.slicer_plate_id)
        .join(Plate, Plate.id == Estimate.plate_id)
        .where(Plate.project_id == record.project_id, Estimate.model_file_id.in_(file_ids))
        .distinct()
    )
    by_file: dict[UUID, list[str]] = defaultdict(list)

    for file_id, number in rows:
        if file_id is not None:
            by_file[file_id].append(number)

    return {file_id: numbers[0] for file_id, numbers in by_file.items() if len(numbers) == 1}


def _turned_down_row(row: TurnedDownFile) -> ImportRowOut:
    return ImportRowOut(
        id=row.id,
        version=1,
        status=ShownStatus.TURNED_DOWN,
        question=None,
        file_name=row.file_name,
        goes_with=[],
        size_bytes=None,
        found=None,
        model_id=None,
        device=Device(row.device) if row.device else None,
        folder_id=row.folder_id,
        is_demo=row.is_demo,
        reason_code=row.code,
        limit=row.limit,
        measured=row.measured,
        created_at=row.created_at,
        finished_at=row.created_at,
    )


def question_code(
    session: Session, record: ImportRecord, known: KnownLibrary | None = None
) -> QuestionCode | None:
    """The one question that is asked now, worked out like the page does."""
    if not record.waits_for_owner or record.status not in receiving.WAITING:
        return None

    # Its place is known, so what comes up there is what filing it would ask.
    if (record.draft or {}).get("belongs_to"):
        subject = drafts.subject_of(session, record)
        shown, _ = review.look_ahead(session, subject, drafts.basis_in(record.draft))

        question = first_open(shown, subject.draft)

        return question.code if question else None

    if place := belonging.question_about_place(session, record, known=known):
        return place.code

    parsed = pairing.parsed_of(record)
    sliced = [one for one in pairing.goes_with(session, record) if one.role == FileRole.MODEL]
    names_no_plate = (
        any((one.found or {}).get("container") == "gcode" for one in sliced) or len(sliced) > 1
    )

    if parsed is not None and len(parsed.plates) > 1 and names_no_plate:
        return QuestionCode.PLATE_PER_FILE

    return None


def _is_open(question: QuestionOut, draft: ImportDraft) -> bool:
    """An answered question stays on the page, so that the answer can be changed."""
    if question.code is QuestionCode.WHICH_PROJECT:
        return draft.which_project is None

    if question.code is QuestionCode.SHAPE_SLICED:
        return draft.shape_sliced is None

    return question.is_required


def first_open(shown: ReviewOut, draft: ImportDraft) -> QuestionOut | None:
    return next((one for one in shown.questions if _is_open(one, draft)), None)


def shown_status(record: ImportRecord, question: QuestionCode | None) -> ShownStatus:
    if record.gone_at is not None and record.status != ImportStatus.DONE:
        return ShownStatus.DISCARDED

    if record.status == ImportStatus.QUEUED:
        return ShownStatus.WAITING

    if record.status == ImportStatus.PARSING:
        return ShownStatus.CHECKING

    # A file of a watched folder can be filed and still have a question.
    if question is not None or record.question is not None:
        return ShownStatus.QUESTION

    if record.status == ImportStatus.DONE:
        return ShownStatus.ADDED

    return ShownStatus.NOT_READ if record.status == ImportStatus.FAILED else ShownStatus.READY
