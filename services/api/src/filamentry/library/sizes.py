"""How large a revision is, measured from its file or by the owner."""

from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from uuid import UUID

from filamentry.library.contracts import FileRole, SizeClass, SizeMm
from filamentry.library.files import size_in_mm
from filamentry.library.models import FileFacts, ModelFile, Revision
from filamentry.library.standings import PartStanding

# A measurement this close to the file says that the file is right (D2, "Fit result").
_SAME_WITHIN = Decimal("0.05")

_SMALL_UP_TO = Decimal(50)
_MEDIUM_UP_TO = Decimal(100)


def longest_side(size: SizeMm) -> Decimal:
    return max(size.x, size.y, size.z)


def size_class(longest_mm: Decimal | None) -> SizeClass:
    if longest_mm is None:
        return SizeClass.UNKNOWN

    if longest_mm <= _SMALL_UP_TO:
        return SizeClass.SMALL

    return SizeClass.MEDIUM if longest_mm <= _MEDIUM_UP_TO else SizeClass.LARGE


def entered_size(revision: Revision) -> SizeMm | None:
    sides = (revision.entered_size_x, revision.entered_size_y, revision.entered_size_z)
    x, y, z = sides

    return None if x is None or y is None or z is None else SizeMm(x, y, z)


def measured_size(
    references: Iterable[ModelFile], facts: Mapping[UUID, FileFacts]
) -> SizeMm | None:
    """The size of the first of these files that has one in a known unit."""
    for reference in references:
        sides = size_in_mm(facts.get(reference.stored_file_id))

        if reference.role == FileRole.MODEL and sides is not None:
            return SizeMm(*sides)

    return None


def part_size(
    part: PartStanding,
    references: Sequence[ModelFile],
    facts: Mapping[UUID, FileFacts],
    *,
    is_only_part: bool,
) -> SizeMm | None:
    """The size of the revision in use. ``references`` are all files of the model."""
    if part.best is None:
        return None

    revision = part.best.revision
    own_files = [one for one in references if one.revision_id == revision.id]
    # A file of the whole model is also that of its only part.
    of_model = [one for one in references if one.revision_id is None] if is_only_part else []
    from_file = measured_size([*own_files, *of_model], facts)
    entered = entered_size(revision)

    if entered is None or from_file is None:
        return entered or from_file

    return from_file if _is_same(entered, from_file) else entered


def _is_same(entered: SizeMm, from_file: SizeMm) -> bool:
    pairs = (
        (entered.x, from_file.x),
        (entered.y, from_file.y),
        (entered.z, from_file.z),
    )

    return all(abs(one - other) <= other * _SAME_WITHIN for one, other in pairs)


def longest_of_model(
    needed: Sequence[PartStanding],
    references: Sequence[ModelFile],
    facts: Mapping[UUID, FileFacts],
    *,
    part_count: int,
) -> Decimal | None:
    """The longest side of the largest needed part. Unknown while the size of one is unknown."""
    sizes = [part_size(part, references, facts, is_only_part=part_count == 1) for part in needed]
    known = [longest_side(size) for size in sizes if size is not None]

    return max(known) if known and len(known) == len(sizes) else None
