"""The shapes of revisions as they are printed: with their scale, so that the same drawing at two
sizes is two shapes. For telling parts apart (D10, "Merge and split")."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports import shapes
from filamentry.imports.figures.facts import PlateObject


def fingerprints_of(
    session: Session, revision_ids: Collection[UUID]
) -> dict[UUID, tuple[str, ...]]:
    """The present shape of each revision, one entry per object of it. A revision without a known
    shape, or with one that couldn't be read, is left out."""
    found = {}

    for revision_id, known in shapes.of_revisions(session, revision_ids).items():
        current = known.current
        placed = [_as_placed(one) for one in current.shapes] if current else []

        if placed and None not in placed:
            found[revision_id] = tuple(one for one in placed if one is not None)

    return found


def _as_placed(entry: PlateObject) -> str | None:
    in_file = entry.placements[0].placed_shape if entry.placements else None

    return in_file or entry.shape


def under_known_names(session: Session, fingerprints: Collection[str]) -> dict[str, str]:
    """Per shape the one that it turned out to be equal to, or itself."""
    in_order = list(dict.fromkeys(fingerprints))
    known = shapes.under_known_names(session, [PlateObject(shape=one) for one in in_order])

    return {one: entry.shape or one for one, entry in zip(in_order, known, strict=True)}


def shape_keys(session: Session, revision_ids: Collection[UUID]) -> dict[UUID, tuple[str, ...]]:
    """Per revision something that is equal for equal shapes, also of two exports of one design."""
    found = fingerprints_of(session, revision_ids)
    names = under_known_names(session, [one for shape in found.values() for one in shape])

    return {
        revision_id: tuple(sorted(names[one] for one in shape))
        for revision_id, shape in found.items()
    }
