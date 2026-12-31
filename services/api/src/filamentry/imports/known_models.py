"""What the library has already, as far as a new file is compared with it."""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import gcode_names
from filamentry.imports.contracts import ImportStatus, PlateRequirement
from filamentry.imports.contracts_adding import ShapeMatch
from filamentry.imports.figure_unit_queue import names_no_unit
from filamentry.imports.models import (
    ImportRecord,
    Plate,
    ProjectObject,
    RevisionShapeRow,
    Shape,
    SlicerProject,
)
from filamentry.imports.parsing.types import ParsedFile
from filamentry.imports.queries import load_requirements
from filamentry.imports.shape_matches import Match
from filamentry.imports.shapes import of_revisions, shapes_of
from filamentry.library import service as library
from filamentry.library.contracts import PartInfo, RevisionRef, SizeUnit
from filamentry.library.units import unit_choices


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
    # Per plate how the objects and parts on it are called, comparable. Not there: nobody knows.
    names_on_plate: Mapping[UUID, frozenset[str]] = field(default_factory=dict)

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

    names_on_plate = _names_on_plates(session, [one for found in plates.values() for one in found])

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
            names_on_plate={
                plate.plate_id: names_on_plate[plate.plate_id]
                for plate in plates[summary.id]
                if names_on_plate.get(plate.plate_id)
            },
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


def _names_on_plates(
    session: Session, plates: Sequence[PlateRequirement]
) -> dict[UUID, frozenset[str]]:
    """An object can have another name than the part that it is, and a sliced file has either."""
    names: defaultdict[UUID, set[str]] = defaultdict(set)
    refs = library.revision_refs(
        session, list({one.revision_id for plate in plates for one in plate.contents})
    )

    for plate in plates:
        names[plate.plate_id].update(plate.unassigned_objects)

        for one in plate.contents:
            ref = refs[one.revision_id]
            names[plate.plate_id].add(ref.part_name or ref.model_name)

    rows = session.execute(
        select(Plate.id, ProjectObject.name)
        .join(ProjectObject, ProjectObject.project_id == Plate.project_id)
        .where(
            Plate.id.in_([plate.plate_id for plate in plates]),
            Plate.objects.has_key(ProjectObject.key),
        )
    )

    for plate_id, name in rows:
        names[plate_id].add(name)

    return {
        plate_id: frozenset(gcode_names.comparable(one) for one in found)
        for plate_id, found in names.items()
    }


def _shapes(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, dict[str, RevisionRef]]:
    of_objects = session.execute(
        select(ProjectObject.fingerprint, ProjectObject.revision_id)
        .join(SlicerProject, SlicerProject.id == ProjectObject.project_id)
        .where(
            SlicerProject.model_id.in_(model_ids),
            ProjectObject.fingerprint.is_not(None),
            ProjectObject.revision_id.is_not(None),
        )
    )
    found = {(row[0], row[1]) for row in of_objects if row[0] and row[1]}
    equal = _equal_shapes(session)
    sizes_before = _sizes_before(session, {revision_id for _, revision_id in found}, equal)
    found = {
        (fingerprint, revision_id)
        for fingerprint, revision_id in found
        if equal.get(fingerprint, fingerprint) not in sizes_before.get(revision_id, ())
    }
    # A revision in another unit has the shape of that size, beside those of its other files.
    is_complete = {revision_id for _, revision_id in found} - sizes_before.keys()
    found |= _shapes_of_older(session, model_ids, is_complete)
    refs = library.revision_refs(session, list({revision_id for _, revision_id in found}))
    known: defaultdict[UUID, dict[str, RevisionRef]] = defaultdict(dict)

    # The newest revision with a shape stands for it.
    for fingerprint, revision_id in sorted(found, key=lambda one: (one[1], one[0])):
        ref = refs.get(revision_id)

        # A deleted revision is no answer, and an older one with this shape can still be.
        if ref is not None and not ref.is_deleted:
            known[ref.model_id][fingerprint] = ref

    return known


def _sizes_before(
    session: Session, revision_ids: Collection[UUID], equal: Mapping[str, str]
) -> dict[UUID, set[str]]:
    """Per revision that got another unit, the shape that its STL had as mm (E23).

    The object of the file keeps the shape of the first read. Only that one is left out: a 3MF
    can place its object with a scale, and is recognised by the shape as placed.
    """
    in_another_unit = {
        revision_id
        for revision_id, unit in unit_choices(session, revision_ids).items()
        if unit not in (SizeUnit.MM, SizeUnit.UNKNOWN)
    }

    if not in_another_unit:
        return {}

    known = of_revisions(session, in_another_unit)
    file_ids = {
        revision_id: UUID(shapes.current.source.file)
        for revision_id, shapes in known.items()
        if shapes.current is not None and shapes.current.source.file is not None
    }
    first_reads = {
        record.model_file_id: ParsedFile.model_validate(record.found)
        for record in session.scalars(
            select(ImportRecord)
            .where(
                ImportRecord.model_file_id.in_(file_ids.values()), ImportRecord.found.is_not(None)
            )
            .order_by(ImportRecord.id)
        )
    }
    before: dict[UUID, set[str]] = {}

    for revision_id, file_id in file_ids.items():
        parsed = first_reads.get(file_id)

        if parsed is None or not names_no_unit(parsed):
            continue

        roots = {
            equal.get(one.fingerprint, one.fingerprint) for one in parsed.objects if one.fingerprint
        }
        current = known[revision_id].current
        now = {
            equal.get(one.shape, one.shape)
            for one in (current.shapes if current else ())
            if one.shape
        }

        # Until it was read in that unit, the size in mm is still the one that counts.
        if now.isdisjoint(roots):
            before[revision_id] = roots

    return before


def _shapes_of_older(
    session: Session, model_ids: Sequence[UUID], known: Collection[UUID]
) -> set[tuple[str, UUID]]:
    """The objects of a project move on to the newest revision. What the ones before look like is
    only known from their files."""
    revision_ids = session.scalars(
        select(RevisionShapeRow.revision_id)
        .join(ImportRecord, ImportRecord.model_file_id == RevisionShapeRow.model_file_id)
        .where(ImportRecord.model_id.in_(model_ids), RevisionShapeRow.revision_id.not_in(known))
        .distinct()
    ).all()

    return {
        (fingerprint, revision_id)
        for revision_id, ref in shapes_of(session, revision_ids).items()
        for fingerprint in ref.fingerprints
    }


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
