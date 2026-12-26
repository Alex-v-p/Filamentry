"""Two revisions side by side, of one model or of two (D2, "Compare")."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.errors import NotFoundError
from filamentry.library.contracts import FitReason, FitResult
from filamentry.library.models import Part
from filamentry.library.page import (
    PageFiles,
    ShapeFiles,
    material_of,
    no_shape_files,
    size_out,
    status_of,
)
from filamentry.library.records import get_revision, revision_owner
from filamentry.library.schemas_page import ComparedRevision, ComparedSides
from filamentry.library.standings import PartStanding, load_standings
from filamentry.library.views import last_good_prints


def compared_sides(
    session: Session,
    first_id: UUID,
    second_id: UUID,
    *,
    shape_files: ShapeFiles = no_shape_files,
) -> ComparedSides:
    """The facts of each side. What differs is worked out by who adds the figures to it."""
    return ComparedSides(
        first=_side(session, first_id, shape_files),
        second=_side(session, second_id, shape_files),
    )


def _side(session: Session, revision_id: UUID, shape_files: ShapeFiles) -> ComparedRevision:
    revision = get_revision(session, revision_id)
    model, part = revision_owner(session, revision)
    parts = load_standings(session, [model.id]).get(model.id, [])
    standing = _standing_of(parts, part)
    item = next(
        (one for one in standing.revisions if one.revision.id == revision_id),
        None,
    )

    if item is None or revision.archived_at is not None:
        raise NotFoundError("This revision does not exist.")

    files = PageFiles(session, model.id, parts, shape_files)
    view_file = files.view_file(item)
    is_poor = item.fit is FitResult.POOR_FIT and item.fit_records

    return ComparedRevision(
        model_id=model.id,
        model_name=model.name,
        part_name=part.name if len(parts) > 1 else None,
        revision_id=revision.id,
        label=revision.label,
        is_in_use=item is standing.best,
        note=revision.notes,
        status=status_of(item),
        reasons=[FitReason(one) for one in item.fit_records[-1].reasons] if is_poor else [],
        size=size_out(files.size_of(item)),
        material=material_of(session, model, parts, item),
        last_good_print=last_good_prints(session, [revision.id]).get(revision.id),
        view_stored_file_id=view_file.stored_file_id if view_file else None,
    )


def _standing_of(parts: list[PartStanding], part: Part) -> PartStanding:
    found = next((one for one in parts if one.part.id == part.id), None)

    if found is None:
        raise NotFoundError("The part of this revision was removed.")

    return found
