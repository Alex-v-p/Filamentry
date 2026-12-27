"""Which file to open for a print, and which one to slice first when there is none (D2, "The file
to print").

A plain .gcode is never one of them: it only gives figures.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.quantities import format_decimal
from filamentry.imports import watched
from filamentry.imports.contracts import EstimateState, FigureSetView, FilamentChoice
from filamentry.imports.figure_schemas import DateInFileOut
from filamentry.imports.folders.models import Folder
from filamentry.imports.models import ImportRecord, Slice
from filamentry.imports.parsing.types import ParsedFile, ParsedPlate
from filamentry.imports.plate_view import files_of, is_current
from filamentry.imports.revision_plates import RevisionPlate
from filamentry.imports.schemas_model_page import (
    FileChoice,
    FilePlate,
    FilesToPrint,
    FileToPrint,
    FolderPlace,
    NamedFile,
    SliceNote,
    SliceReason,
)
from filamentry.imports.values import plate_key
from filamentry.library import service as library
from filamentry.library.schemas_page import LibraryFileRow

_SLICED = ("project_3mf", "sliced_3mf")

# The worst one first.
_WORST_FIRST = (
    EstimateState.OLD,
    EstimateState.COULDNT_COMPARE,
    EstimateState.NOT_CONFIRMED,
    EstimateState.INCOMPLETE,
    EstimateState.CURRENT,
)


@dataclass(frozen=True)
class _Sliced:
    """A file that holds a slice of a plate, with the figures from it."""

    model_file_id: UUID
    figures: FigureSetView


@dataclass(frozen=True)
class PrintFiles:
    """Per plate the figures that this print goes by, and the files for the screen."""

    figures: Mapping[UUID, FigureSetView | None]
    shown: FilesToPrint
    # Per plate the file to print. A plate without one is left out.
    files: Mapping[UUID, UUID] = field(default_factory=dict)


def files_to_print(
    session: Session,
    model_id: UUID,
    plates: Sequence[RevisionPlate],
    *,
    filaments: Mapping[UUID, Sequence[FilamentChoice]] | None = None,
    chosen_file_id: UUID | None = None,
) -> PrintFiles:
    """``filaments``: another filament than the plate has, which the owner approved for this print.

    ``chosen_file_id``: the file under "Change". Its own figures count for this print then.

    ASSUMPTION(file-of-a-print): no print remembers the file it was printed from, so the file of
    the print that fit or of the last good print can't go first. The figures in use decide, and
    without those the newest current file.
    """
    rows = {row.id: row for row in library.files_of_page(session, model_id)}
    can_print = _printable(session, [one.plate.plate_id for one in plates])
    files: dict[UUID, UUID] = {}
    figures: dict[UUID, FigureSetView | None] = {}
    choices: list[tuple[UUID, _Sliced]] = []
    notes: list[_NoFile] = []

    for one in plates:
        plate_id = one.plate.plate_id
        wanted = (filaments or {}).get(plate_id)
        sets = one.figures.for_filament(wanted)
        sliced = [
            _Sliced(file_id, found)
            for found in sets
            if found.summary.origin in _SLICED
            for file_id in files_of(found)
            if file_id in rows and (plate_id, file_id) in can_print
        ]
        choices += [(plate_id, option) for option in sliced]
        chosen = next((one for one in sliced if one.model_file_id == chosen_file_id), None)
        file = chosen or next((one for one in sliced if is_current(one.figures)), None)

        if chosen is not None:
            figures[plate_id] = chosen.figures
        else:
            figures[plate_id] = _without_choice(one, sets, file, is_other=wanted is not None)

        # An old file isn't the one to print any more, also when the owner chose it.
        if file is not None and is_current(file.figures):
            files[plate_id] = file.model_file_id
        else:
            reason, because_of = _why_none(
                figures[plate_id], sliced, rows, is_other=wanted is not None
            )
            notes.append(_NoFile(one, reason, because_of))

    named = _Names(session, rows)

    return PrintFiles(
        figures=figures,
        files=files,
        shown=FilesToPrint(
            files=_files(plates, files, named),
            slice_first=_notes(notes, named),
            choices=_choices(choices, rows, set(files.values()) | {chosen_file_id}),
        ),
    )


def _printable(session: Session, plate_ids: Sequence[UUID]) -> set[tuple[UUID, UUID]]:
    found = session.execute(
        select(Slice.plate_id, Slice.model_file_id).where(
            Slice.plate_id.in_(plate_ids), Slice.has_printable_payload
        )
    )

    return {(row.plate_id, row.model_file_id) for row in found}


def _without_choice(
    one: RevisionPlate, sets: Sequence[FigureSetView], file: _Sliced | None, *, is_other: bool
) -> FigureSetView | None:
    """The figures in use when they count: a confirmed .gcode or your own can be newer than the
    file. Else those of the file."""
    shown = one.figures.shown if not is_other else next(iter(sets), None)

    if shown is not None and is_current(shown):
        return shown

    return file.figures if file is not None and is_current(file.figures) else shown


# --- No file to print -----------------------------------------------------------------------------


@dataclass(frozen=True)
class _NoFile:
    plate: RevisionPlate
    reason: SliceReason
    because_of: UUID | None


def _why_none(
    figures: FigureSetView | None,
    sliced: Sequence[_Sliced],
    rows: Mapping[UUID, LibraryFileRow],
    *,
    is_other: bool,
) -> tuple[SliceReason, UUID | None]:
    if sliced:
        return SliceReason.SLICED_BEFORE_CHANGE, sliced[0].model_file_id

    if figures is None:
        return (SliceReason.OTHER_FILAMENT if is_other else SliceReason.NEVER_SLICED), None

    file_id = figures.summary.model_file_id
    named = file_id if file_id in rows else None

    match figures.summary.origin:
        case "gcode":
            return SliceReason.FIGURES_FROM_GCODE, named
        case "typed":
            reason = SliceReason.OTHER_FILAMENT if is_other else SliceReason.FIGURES_ENTERED
            return reason, None
        case "last_print":
            return SliceReason.FIGURES_FROM_LAST_PRINT, None

    return SliceReason.ONLY_ESTIMATES, named


def _notes(notes: Sequence[_NoFile], named: _Names) -> list[SliceNote]:
    """Plates with the same file and reason are one note."""
    grouped: defaultdict[tuple[SliceReason, UUID | None, UUID | None, UUID | None], list[_NoFile]]
    grouped = defaultdict(list)

    for note in notes:
        first = note.plate.plate.slice_first
        key = (
            note.reason,
            note.because_of,
            first.model_file_id if first else None,
            first.gone_file_id if first else None,
        )
        grouped[key].append(note)

    return [
        SliceNote(
            plates=[_plate_out(note.plate) for note in of_file],
            reason=reason,
            because_of=named.file(because_of),
            slice_first=named.file(first_id),
            gone_project=named.file(gone_id),
        )
        for (reason, because_of, first_id, gone_id), of_file in grouped.items()
    ]


def _plate_out(one: RevisionPlate) -> FilePlate:
    return FilePlate(
        plate_id=one.plate.plate_id, name=one.plate.name, number=one.plate.slicer_plate_id
    )


# --- The files ------------------------------------------------------------------------------------


class _Names:
    """What the library and the imports know about files, each read once."""

    def __init__(self, session: Session, rows: Mapping[UUID, LibraryFileRow]) -> None:
        self._session = session
        self.rows = rows
        self._records: dict[UUID, ImportRecord | None] = {}

    def record(self, model_file_id: UUID) -> ImportRecord | None:
        if model_file_id not in self._records:
            self._records[model_file_id] = self._session.scalar(
                select(ImportRecord)
                .where(ImportRecord.model_file_id == model_file_id)
                .order_by(ImportRecord.found.is_(None), ImportRecord.id.desc())
                .limit(1)
            )

        return self._records[model_file_id]

    def place(self, model_file_id: UUID) -> FolderPlace | None:
        row = self.rows.get(model_file_id)

        if row is None or row.watched_path is None:
            return None

        record = self.record(model_file_id)
        folder = (
            self._session.get(Folder, record.folder_id)
            if record is not None and record.folder_id is not None
            else None
        )

        return FolderPlace(
            folder_name=folder.name if folder else watched.folder_name(), path=row.watched_path
        )

    def file(self, model_file_id: UUID | None) -> NamedFile | None:
        """Also a file that is gone: its name of that time."""
        if model_file_id is None:
            return None

        row = self.rows.get(model_file_id)

        if row is not None:
            return NamedFile(
                model_file_id=model_file_id, name=row.name, place=self.place(model_file_id)
            )

        record = self.record(model_file_id)

        return NamedFile(
            model_file_id=model_file_id,
            name=record.file_name if record else None,
            can_be_downloaded=False,
        )


def _files(
    plates: Sequence[RevisionPlate], files: Mapping[UUID, UUID], named: _Names
) -> list[FileToPrint]:
    per_file: defaultdict[UUID, list[RevisionPlate]] = defaultdict(list)

    for one in plates:
        if one.plate.plate_id in files:
            per_file[files[one.plate.plate_id]].append(one)

    return [_file_out(file_id, of_file, named) for file_id, of_file in per_file.items()]


def _file_out(file_id: UUID, plates: Sequence[RevisionPlate], named: _Names) -> FileToPrint:
    row = named.rows[file_id]
    record = named.record(file_id)
    parsed = ParsedFile.model_validate(record.found) if record and record.found else None
    in_file = _plate_in_file(parsed, plates[0].plate.slicer_plate_id) if parsed else None
    sliced_at = in_file.sliced_at if in_file else None

    return FileToPrint(
        model_file_id=file_id,
        name=row.name,
        size_bytes=row.size_bytes,
        revision_id=row.revision_id,
        revision_label=row.revision_label,
        plates=[_plate_out(one) for one in plates],
        plates_in_file=len(parsed.plates) if parsed else None,
        sliced_at=DateInFileOut(day=sliced_at.day, at=sliced_at.at) if sliced_at else None,
        slicer=(parsed.estimate_tool or parsed.authoring_tool) if parsed else None,
        printer_model=parsed.printer_model if parsed else None,
        nozzle_mm=format_decimal(parsed.nozzle_mm) if parsed and parsed.nozzle_mm else None,
        added_at=row.added_at,
        place=named.place(file_id),
        missing_since=row.missing_since,
    )


def _plate_in_file(parsed: ParsedFile, number: str) -> ParsedPlate | None:
    for one in parsed.plates:
        if plate_key(one.slicer_plate_id) == plate_key(number):
            return one

    return parsed.plates[0] if len(parsed.plates) == 1 else None


def _choices(
    options: Sequence[tuple[UUID, _Sliced]],
    rows: Mapping[UUID, LibraryFileRow],
    chosen: set[UUID | None],
) -> list[FileChoice]:
    """All sliced files for this filament, the newest first."""
    per_file: defaultdict[UUID, dict[UUID, EstimateState]] = defaultdict(dict)

    for plate_id, option in options:
        per_file[option.model_file_id][plate_id] = option.figures.verdict.state

    newest_first = sorted(per_file, key=lambda one: (rows[one].added_at, one), reverse=True)

    return [
        FileChoice(
            model_file_id=file_id,
            name=rows[file_id].name,
            plate_ids=list(per_file[file_id]),
            state=min(per_file[file_id].values(), key=_WORST_FIRST.index),
            is_chosen=file_id in chosen,
        )
        for file_id in newest_first
    ]
