"""What the library has already, as far as a new file is compared with it."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import gcode_names
from filamentry.imports.contracts import ImportStatus, PlateRequirement
from filamentry.imports.contracts_adding import ShapeMatch
from filamentry.imports.models import ImportRecord, Plate, ProjectObject, Shape, SlicerProject
from filamentry.imports.queries import load_requirements
from filamentry.imports.shape_matches import Match
from filamentry.library import service as library
from filamentry.library.contracts import PartInfo, RevisionRef


@dataclass(frozen=True)
class KnownModel:
    model_id: UUID
    name: str
    is_archived: bool
    is_demo: bool
    added_at: datetime
    parts: tuple[PartInfo, ...]
    file_names: tuple[str, ...]
    plates: tuple[PlateRequirement, ...]
    # Every shape of its files, each with the revision that it is.
    shapes: Mapping[str, RevisionRef] = field(default_factory=dict)

    @property
    def names(self) -> tuple[str, ...]:
        """Its own name, those of its parts and those of its files (D3, "The same name")."""
        parts = tuple(part.name for part in self.parts if part.name)

        return (self.name, *parts, *self.file_names)

    def is_called(self, name: str) -> bool:
        wanted = gcode_names.comparable(name)

        return any(gcode_names.comparable(one) == wanted for one in self.names)


def load_models(session: Session, model_ids: Sequence[UUID] | None = None) -> list[KnownModel]:
    """Models with a plate or a file, the newest first. Archived ones are marked."""
    if model_ids is None:
        model_ids = list(
            session.scalars(
                select(Plate.model_id)
                .union(
                    select(SlicerProject.model_id),
                    select(ImportRecord.model_id).where(
                        ImportRecord.model_id.is_not(None),
                        ImportRecord.status == ImportStatus.DONE,
                    ),
                )
                .order_by("model_id")
            )
        )

    summaries = library.model_summaries(session, model_ids)
    parts = library.parts_of_models(session, model_ids)
    files = _file_names(session, model_ids)
    shapes = _shapes(session, model_ids)
    plates: defaultdict[UUID, list[PlateRequirement]] = defaultdict(list)

    for plate in load_requirements(session, Plate.model_id.in_(model_ids)):
        plates[plate.model_id].append(plate)

    found = [
        KnownModel(
            model_id=summary.id,
            name=summary.name,
            is_archived=summary.archived_at is not None,
            is_demo=summary.is_demo,
            added_at=summary.added_at,
            parts=tuple(parts.get(summary.id, ())),
            file_names=tuple(files[summary.id]),
            plates=tuple(plates[summary.id]),
            shapes=shapes.get(summary.id, {}),
        )
        for summary in summaries
    ]

    return sorted(found, key=lambda one: one.added_at, reverse=True)


def _file_names(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, list[str]]:
    names: defaultdict[UUID, list[str]] = defaultdict(list)

    for model_id, name in session.execute(
        select(ImportRecord.model_id, ImportRecord.file_name)
        .where(ImportRecord.model_id.in_(model_ids), ImportRecord.status == ImportStatus.DONE)
        .order_by(ImportRecord.id)
    ):
        if model_id is not None:
            names[model_id].append(name)

    return names


def _shapes(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, dict[str, RevisionRef]]:
    rows = session.execute(
        select(SlicerProject.model_id, ProjectObject.fingerprint, ProjectObject.revision_id)
        .join(SlicerProject, SlicerProject.id == ProjectObject.project_id)
        .where(
            SlicerProject.model_id.in_(model_ids),
            ProjectObject.fingerprint.is_not(None),
            ProjectObject.revision_id.is_not(None),
        )
        # The newest revision with a shape stands for it.
        .order_by(ProjectObject.revision_id)
    ).all()
    refs = library.revision_refs(session, [row[2] for row in rows if row[2]])
    known: defaultdict[UUID, dict[str, RevisionRef]] = defaultdict(dict)

    for model_id, fingerprint, revision_id in rows:
        if fingerprint and revision_id in refs:
            known[model_id][fingerprint] = refs[revision_id]

    return known


# --- Comparing shapes -----------------------------------------------------------------------------


@dataclass(frozen=True)
class ShapeIndex:
    """Which known shapes a shape of the file is the same as, or looks like."""

    same_as: Mapping[str, str]  # a shape to the first one that it is equal to
    matches: Sequence[Match] = ()

    def _root(self, fingerprint: str) -> str:
        return self.same_as.get(fingerprint, fingerprint)

    def compare(self, fingerprint: str, known: str) -> ShapeMatch:
        if self._root(fingerprint) == self._root(known):
            return ShapeMatch.SAME

        results = [
            one.result
            for one in self.matches
            if one.fingerprint == fingerprint and self._root(one.known) == self._root(known)
        ]

        return results[0] if results else ShapeMatch.DIFFERENT

    def best(
        self, fingerprint: str, shapes: Mapping[str, RevisionRef]
    ) -> tuple[ShapeMatch, RevisionRef] | None:
        """The nearest of these shapes: equal, then close, then mirrored."""
        results = {known: self.compare(fingerprint, known) for known in shapes}

        for wanted in (ShapeMatch.SAME, ShapeMatch.CLOSE, ShapeMatch.MIRRORED):
            for known, result in results.items():
                if result is wanted:
                    return wanted, shapes[known]

        return None


def _equal_shapes(session: Session) -> dict[str, str]:
    rows = session.execute(
        select(Shape.fingerprint, Shape.same_as).where(Shape.same_as.is_not(None))
    )

    return {row[0]: row[1] for row in rows if row[1]}


def shape_index(session: Session, matches: Sequence[Match]) -> ShapeIndex:
    return ShapeIndex(_equal_shapes(session), matches)


class KnownLibrary:
    """Everything a file is compared with, read once for a whole list of files."""

    def __init__(self, session: Session, model_ids: Sequence[UUID] | None = None) -> None:
        self._session = session
        self._model_ids = model_ids

    @cached_property
    def models(self) -> list[KnownModel]:
        return load_models(self._session, self._model_ids)

    @cached_property
    def _same_as(self) -> dict[str, str]:
        return _equal_shapes(self._session)

    def index(self, matches: Sequence[Match]) -> ShapeIndex:
        return ShapeIndex(self._same_as, matches)
