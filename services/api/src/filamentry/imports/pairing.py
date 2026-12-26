"""Which files of one drop belong together, so that they are one import.

Worked out each time a file was read. The page sends the files one by one, so the first of a pair
often waits before the second is there.
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.imports import gcode_names, locks
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.models import ImportRecord
from filamentry.imports.parsing.types import FileContainer, ParsedFile
from filamentry.imports.values import normalised_name, plate_key
from filamentry.library.contracts import FileRole

_READ = (ImportStatus.READY, ImportStatus.FAILED)


def parsed_of(record: ImportRecord) -> ParsedFile | None:
    return ParsedFile.model_validate(record.found) if record.found else None


def goes_with(session: Session, record: ImportRecord) -> list[ImportRecord]:
    """The files that go with this import, in the order in which they came."""
    return list(
        session.scalars(
            select(ImportRecord)
            .where(ImportRecord.goes_with_id == record.id, ImportRecord.gone_at.is_(None))
            .order_by(ImportRecord.id)
        )
    )


def pair(session: Session, record: ImportRecord) -> None:
    """Joins the files of this drop that surely belong together."""
    if record.drop_id is None:
        return

    # Before the lock below, as the worker does: a file that just came isn't seen by others yet.
    locks.lock_drop(session, record.id)
    # Two files of one drop can be read at the same moment.
    session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"drop:{record.drop_id}", 0)))
    )
    free = list(
        session.scalars(
            select(ImportRecord)
            .where(
                ImportRecord.drop_id == record.drop_id,
                ImportRecord.waits_for_owner,
                ImportRecord.model_draft_id.is_(None),
                ImportRecord.goes_with_id.is_(None),
                ImportRecord.kept_apart.is_(False),
                ImportRecord.gone_at.is_(None),
                ImportRecord.status != ImportStatus.DONE,
            )
            .order_by(ImportRecord.id)
            .execution_options(populate_existing=True)
        )
    )
    # What the owner already said about a file stays true: such a file is no partner any more.
    open_ones = [one for one in free if not (one.draft or {}).get("belongs_to")]
    # While others are read, a file that waits for them stays alone; the last one that is read
    # looks again.
    is_whole_drop = all(one.status in _READ for one in free)
    read = [one for one in open_ones if one.status in _READ]
    _pair_sliced_files(session, read, is_whole_drop=is_whole_drop)

    if is_whole_drop:
        _join_side_files(session, [one for one in read if one.goes_with_id is None])


def _join(partner: ImportRecord, main: ImportRecord) -> None:
    partner.goes_with_id = main.id
    main.updated_at = utc_now()


def _pair_sliced_files(
    session: Session, records: Sequence[ImportRecord], *, is_whole_drop: bool
) -> None:
    files = [(one, parsed) for one in records if (parsed := parsed_of(one)) is not None]
    sliced = [(one, parsed) for one, parsed in files if _is_sliced(parsed)]
    shapes = [(one, parsed) for one, parsed in files if parsed.geometry and not _is_sliced(parsed)]
    waiting = _sliced_files_of(session, [one.id for one, _ in shapes])

    for record, parsed in sliced:
        mains = [
            main
            for main, project in shapes
            if _belong_together(main, project, record, parsed, is_alone=len(files) == 2)
        ]

        # Two projects that both fit: nobody can tell which one it is for.
        if len(mains) != 1:
            continue

        [main] = mains
        is_plain_shape = len(_plates_of(main)) < 2 and parsed.container is FileContainer.GCODE

        # A plain STL has one plate, so several .gcode files stay imports of their own.
        if is_plain_shape and (
            not is_whole_drop
            or waiting.get(main.id)
            or sum(_shares_name(main, one) for one, _ in sliced) > 1
        ):
            continue

        _join(record, main)


def _sliced_files_of(session: Session, main_ids: Sequence[UUID]) -> dict[UUID, int]:
    rows = session.execute(
        select(ImportRecord.goes_with_id, func.count())
        .where(ImportRecord.goes_with_id.in_(main_ids), ImportRecord.role == FileRole.MODEL)
        .group_by(ImportRecord.goes_with_id)
    )

    return {main_id: number for main_id, number in rows if main_id is not None}


def _is_sliced(parsed: ParsedFile) -> bool:
    return parsed.container in (FileContainer.GCODE, FileContainer.SLICED_3MF)


def _plates_of(record: ImportRecord) -> list[object]:
    return list((record.found or {}).get("plates") or ())


def _shares_name(main: ImportRecord, other: ImportRecord) -> bool:
    name = gcode_names.base_name(other.file_name, parsed_of(other))

    return gcode_names.is_named_in(gcode_names.comparable(main.file_name), name)


def _belong_together(
    main: ImportRecord,
    project: ParsedFile,
    other: ImportRecord,
    sliced: ParsedFile,
    *,
    is_alone: bool,
) -> bool:
    if sliced.container is FileContainer.SLICED_3MF:
        # One exported plate of twelve is still a pair; fewer than half of its plates is not.
        matched = matching_plates(project, sliced)
        in_file = [plate for plate in sliced.plates if plate.has_slice or plate.channels]

        return bool(in_file) and 2 * len(matched) >= len(in_file)

    if len(project.plates) < 2:
        return is_alone or _shares_name(main, other)

    names = [main.file_name, *(plate.name or "" for plate in project.plates)]
    names += [entry.name or "" for entry in project.objects]
    known = {word for name in names for word in gcode_names.words(gcode_names.comparable(name))}

    return bool(known & gcode_names.words(gcode_names.base_name(other.file_name, sliced)))


def matching_plates(project: ParsedFile, sliced: ParsedFile) -> dict[str, str]:
    """Per plate of the sliced file its plate in the project: the same number and name."""
    known = {plate_key(plate.slicer_plate_id): plate for plate in project.plates}
    found = {}

    for plate in sliced.plates:
        other = known.get(plate_key(plate.slicer_plate_id))

        if other is None or not (plate.has_slice or plate.channels):
            continue

        if not (plate.name and other.name) or (
            normalised_name(plate.name) == normalised_name(other.name)
        ):
            found[plate.slicer_plate_id] = other.slicer_plate_id

    return found


def _join_side_files(session: Session, records: Sequence[ImportRecord]) -> None:
    """Photos, notes and CAD files go with the one model file of their drop. Without one, or with
    several, one page asks for all of them."""
    side_files = [one for one in records if one.role != FileRole.MODEL]
    models = [one for one in records if one.role == FileRole.MODEL]

    if not side_files:
        return

    main = models[0] if len(models) == 1 else side_files[0]

    for one in side_files:
        if one.id != main.id:
            _join(one, main)


def keep_apart(session: Session, import_id: UUID) -> None:
    """ "Keep them apart": each sliced file becomes an import of its own. Photos stay."""
    # Receiving a file ends in pairing it, so this can't stand at the top.
    from filamentry.imports.receiving import load_waiting

    record = load_waiting(session, import_id)
    draft = dict(record.draft or {})

    # What was chosen per sliced file says nothing any more.
    for field in ("files", "ticks"):
        draft.pop(field, None)

    record.draft = draft

    for partner in goes_with(session, record):
        if partner.role == FileRole.MODEL:
            partner.goes_with_id = None
            partner.kept_apart = True
