"""How large a revision is. ``size_of`` is the only place that decides it (D2, "Size and units").

The page of a model, search, the filters and Compare all use it. A tag is never read as a size.
"""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError
from filamentry.core.quantities import format_decimal
from filamentry.core.signals import Provenance
from filamentry.library.contracts import (
    FileRole,
    MeasuredSize,
    RevisionSize,
    SizeClass,
    SizeMm,
    SizeOrigin,
    SizeUnit,
)
from filamentry.library.files import MILLIMETRES
from filamentry.library.models import FileFacts, Model, ModelFile, Revision
from filamentry.library.standings import PartStanding

# A measurement this close to the file says that the file is right (D2, "Fit result").
_SAME_WITHIN = Decimal("0.05")
_LARGEST_MEASURED = Decimal(10_000)

_SMALL_UP_TO = Decimal(50)
_MEDIUM_UP_TO = Decimal(100)

# In the order in which a measurement is compared with them.
_MEASURED_IN = (SizeUnit.MM, SizeUnit.INCH, SizeUnit.CM)
_MM_PER_UNIT = {
    SizeUnit.MM: Decimal(1),
    SizeUnit.INCH: Decimal("25.4"),
    SizeUnit.CM: Decimal(10),
    SizeUnit.METRE: Decimal(1000),
}

type Facts = Mapping[UUID, FileFacts]
# Per revision the file with its shape, from ``shape_files.py``.
type ShapeFiles = Mapping[UUID, UUID]


# --- One revision -------------------------------------------------------------------------------


def size_of(revision: Revision, facts: FileFacts | None) -> RevisionSize:
    """``facts`` are those of the file with the shape of the revision, if it has one.

    The unit is that of the file, else the owner's, else millimetres are assumed. The owner's own
    measurement counts instead when a side differs more than 5 % from the file.
    """
    from_file = _size_in_file(revision, facts)
    measured = measured_by_owner(revision)

    if measured is None:
        return from_file

    from_file = replace(from_file, measured=measured)

    if from_file.value is not None and is_close(measured, from_file.value):
        return from_file

    return replace(
        from_file,
        value=_completed(measured, from_file.value),
        origin=SizeOrigin.MEASURED,
        set_at=revision.entered_size_at,
        per_plate=(),
        in_file=from_file.value,
        in_file_origin=from_file.origin,
    )


def _size_in_file(revision: Revision, facts: FileFacts | None) -> RevisionSize:
    if facts is None or facts.size_x is None or facts.size_y is None or facts.size_z is None:
        return RevisionSize()

    numbers = SizeMm(facts.size_x, facts.size_y, facts.size_z)
    plates = [
        SizeMm(Decimal(x), Decimal(y), Decimal(z)) for x, y, z in facts.plate_sizes or ()
    ] or [numbers]
    numbers = max(plates, key=_volume)
    has_unit = file_has_unit(facts)

    if has_unit:
        mm_per_unit, origin, set_at = MILLIMETRES[facts.unit or ""], SizeOrigin.FILE, None
    elif revision.unit_choice is None:
        mm_per_unit, origin, set_at = Decimal(1), SizeOrigin.ASSUMED_MM, None
    elif revision.unit_choice == SizeUnit.UNKNOWN:
        return RevisionSize(file_numbers=numbers, set_at=revision.unit_set_at)
    else:
        mm_per_unit = _MM_PER_UNIT[SizeUnit(revision.unit_choice)]
        origin, set_at = SizeOrigin.SET_BY_YOU, revision.unit_set_at

    per_plate = tuple(_scaled(one, mm_per_unit) for one in plates)

    return RevisionSize(
        value=max(per_plate, key=_volume),
        origin=origin,
        set_at=set_at,
        per_plate=per_plate if len(per_plate) > 1 else (),
        file_numbers=numbers,
        mm_per_unit=mm_per_unit,
        file_has_unit=has_unit,
    )


def file_has_unit(facts: FileFacts) -> bool:
    """Whether the file itself says it. The unit of the sample data was typed in, not read."""
    return facts.unit in MILLIMETRES and facts.unit_provenance != Provenance.MANUAL


def unit_of(facts: FileFacts, revision: Revision | None) -> tuple[str | None, str | None]:
    """The unit of the numbers in a file, and who says it. As in ``size_of``: the file itself goes
    first, then the owner. Nobody said anything: what was typed in with the sample data, if any."""
    if revision is None or revision.unit_choice is None or file_has_unit(facts):
        return facts.unit, facts.unit_provenance

    if revision.unit_choice == SizeUnit.UNKNOWN:
        return None, None

    return revision.unit_choice, Provenance.MANUAL


def unit_that_fits(measured: MeasuredSize, numbers: SizeMm) -> SizeUnit | None:
    """The unit in which the numbers of a file agree with what the owner measured."""
    return next(
        (
            unit
            for unit in _MEASURED_IN
            if is_close(measured, _scaled(numbers, _MM_PER_UNIT[unit]))
        ),
        None,
    )


def is_close(measured: MeasuredSize, size: SizeMm) -> bool:
    """Whether every side that was measured is within 5 %."""
    return all(
        one is None or abs(one - other) <= other * _SAME_WITHIN
        for one, other in zip(measured.sides, (size.x, size.y, size.z), strict=True)
    )


def _completed(measured: MeasuredSize, size: SizeMm | None) -> SizeMm | None:
    """The measured sides with the others from the file. None while a side is unknown."""
    x, y, z = measured.sides

    if size is not None:
        return SizeMm(
            size.x if x is None else x, size.y if y is None else y, size.z if z is None else z
        )

    return None if x is None or y is None or z is None else SizeMm(x, y, z)


def _scaled(size: SizeMm, factor: Decimal) -> SizeMm:
    return SizeMm(size.x * factor, size.y * factor, size.z * factor)


def _volume(size: SizeMm) -> Decimal:
    return size.x * size.y * size.z


# --- What the owner measured --------------------------------------------------------------------


def measured_by_owner(record: Revision | Model) -> MeasuredSize | None:
    """Of a revision, or of a model that has no revision yet. None: nothing was measured."""
    found = MeasuredSize(record.entered_size_x, record.entered_size_y, record.entered_size_z)

    return found if any(side is not None for side in found.sides) else None


def change_measured_size(
    record: Revision | Model, measured: MeasuredSize | None
) -> MeasuredSize | None:
    """Stores another measurement and returns the one before. The size of the file stays."""
    old = measured_by_owner(record)

    if measured is not None and all(side is None for side in measured.sides):
        measured = None

    if measured == old:
        return old

    for side in measured.sides if measured else ():
        if side is not None and side <= 0:
            raise InvalidInputError("Enter sizes above 0 mm.")

        if side is not None and side > _LARGEST_MEASURED:
            raise InvalidInputError("Enter sizes of at most 10,000 mm.")

    x, y, z = measured.sides if measured else (None, None, None)
    record.entered_size_x, record.entered_size_y, record.entered_size_z = x, y, z
    record.entered_size_at = utc_now() if measured else None

    return old


def size_in_words(size: MeasuredSize | None) -> str | None:
    if size is None:
        return None

    sides = ["unknown" if side is None else format_decimal(side) for side in size.sides]

    return " × ".join(sides) + " mm"


# --- Of a model ---------------------------------------------------------------------------------


def size_file(
    revision_id: UUID,
    references: Sequence[ModelFile],
    facts: Facts,
    *,
    is_only_part: bool,
    shape_file_id: UUID | None = None,
) -> ModelFile | None:
    """The file that the size and the 3D view of a revision come from.

    ``shape_file_id`` is the file that holds its shape, from ``shape_files.py``: a newer file can
    hold another one. Without it the newest file with a size counts. ``references`` are all files
    of the model.
    """
    files = _files_with_size(revision_id, references, facts, is_only_part=is_only_part)
    with_shape = next((one for one in files if one.id == shape_file_id), None)

    return with_shape or next(reversed(files), None)


def possible_sizes(
    revision: Revision, references: Sequence[ModelFile], facts: Facts, *, is_only_part: bool
) -> set[SizeMm | None]:
    """The sizes that the revision can have, depending on which of its files has the shape."""
    files = _files_with_size(revision.id, references, facts, is_only_part=is_only_part)

    return {size_of(revision, facts.get(one.stored_file_id)).value for one in files}


def _files_with_size(
    revision_id: UUID, references: Sequence[ModelFile], facts: Facts, *, is_only_part: bool
) -> list[ModelFile]:
    """The files of the whole model first, then those of the revision, each the oldest first."""
    measurable = [
        one
        for one in references
        if one.role == FileRole.MODEL
        and (found := facts.get(one.stored_file_id)) is not None
        and found.size_x is not None
    ]
    own = [one for one in measurable if one.revision_id == revision_id]
    # A file of the whole model is also that of its only part.
    of_model = [one for one in measurable if one.revision_id is None] if is_only_part else []

    return [*of_model, *own]


def part_size(
    part: PartStanding,
    references: Sequence[ModelFile],
    facts: Facts,
    shape_files: ShapeFiles,
    *,
    is_only_part: bool,
) -> SizeMm | None:
    """The size of the revision in use."""
    if part.best is None:
        return None

    revision = part.best.revision
    file = size_file(
        revision.id,
        references,
        facts,
        is_only_part=is_only_part,
        shape_file_id=shape_files.get(revision.id),
    )

    return size_of(revision, facts.get(file.stored_file_id) if file else None).value


def size_without_revision(model: Model) -> RevisionSize:
    """What the owner typed for a model that is only a link so far."""
    measured = measured_by_owner(model)

    if measured is None:
        return RevisionSize()

    return RevisionSize(
        value=_completed(measured, None),
        origin=SizeOrigin.MEASURED,
        set_at=model.entered_size_at,
        measured=measured,
    )


def model_size(
    model: Model,
    only_part: PartStanding,
    references: Sequence[ModelFile],
    facts: Facts,
    shape_files: ShapeFiles,
) -> SizeMm | None:
    """The size of a model with one part."""
    if only_part.best is None:
        return size_without_revision(model).value

    return part_size(only_part, references, facts, shape_files, is_only_part=True)


def longest_of_model(
    model: Model,
    needed: Sequence[PartStanding],
    references: Sequence[ModelFile],
    facts: Facts,
    shape_files: ShapeFiles,
    *,
    part_count: int,
) -> Decimal | None:
    """The longest side of the largest needed part. Unknown while the size of one is unknown."""
    if part_count == 1:
        sizes = [model_size(model, part, references, facts, shape_files) for part in needed]
    else:
        sizes = [
            part_size(part, references, facts, shape_files, is_only_part=False) for part in needed
        ]

    known = [longest_side(size) for size in sizes if size is not None]

    return max(known) if known and len(known) == len(sizes) else None


def longest_side(size: SizeMm) -> Decimal:
    return max(size.x, size.y, size.z)


def size_class(longest_mm: Decimal | None) -> SizeClass:
    if longest_mm is None:
        return SizeClass.UNKNOWN

    if longest_mm <= _SMALL_UP_TO:
        return SizeClass.SMALL

    return SizeClass.MEDIUM if longest_mm <= _MEDIUM_UP_TO else SizeClass.LARGE
