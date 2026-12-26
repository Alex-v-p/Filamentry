"""Which file holds the shape of a revision: the one that its size and its 3D view come from.

Only ``imports`` knows it, because a newer file can hold another shape (D2, "Size and units"). The
library may not call ``imports``, so it asks through ``core/listeners.py``. Everything that shows
or uses a size asks here, so that it is the same everywhere.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.listeners import announce
from filamentry.library.models import ModelFile
from filamentry.library.sizes import Facts, possible_sizes
from filamentry.library.standings import PartStanding


@dataclass(frozen=True)
class ShapeFilesAsked:
    """A question. The one who listens puts the file of each revision in ``found``.

    A revision without a known shape is left out; the newest file with a size then counts.
    """

    revision_ids: frozenset[UUID]
    found: dict[UUID, UUID] = field(default_factory=dict)


def shape_files(session: Session, revision_ids: Collection[UUID]) -> Mapping[UUID, UUID]:
    """Per revision the reference to the file with its shape."""
    if not revision_ids:
        return {}

    question = ShapeFilesAsked(frozenset(revision_ids))
    announce(session, question)

    return question.found


def shape_files_in_use(
    session: Session,
    parts_by_model: Mapping[UUID, Sequence[PartStanding]],
    files_by_model: Mapping[UUID, Sequence[ModelFile]],
    facts: Facts,
) -> Mapping[UUID, UUID]:
    """Of the revisions in use, for a list with only their sizes.

    The answer costs work per revision, so it is only asked where the files give another size.
    """
    revision_ids = set()

    for model_id, parts in parts_by_model.items():
        for part in parts:
            if part.best is None:
                continue

            sizes = possible_sizes(
                part.best.revision,
                files_by_model.get(model_id, ()),
                facts,
                is_only_part=len(parts) == 1,
            )

            if len(sizes) > 1:
                revision_ids.add(part.best.revision.id)

    return shape_files(session, revision_ids)
