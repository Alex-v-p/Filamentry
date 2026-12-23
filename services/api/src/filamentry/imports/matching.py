"""Which plate an externally started job was, and which project an export belongs to.

Only an identical, unambiguous payload is certain. Everything else is a suggestion with reasons.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports.contracts import ExternalJobHint, MatchCandidate, PlateRequirement
from filamentry.imports.models import Plate, Slice, SlicerProject
from filamentry.imports.parsing.types import ParsedFile
from filamentry.imports.queries import load_requirements
from filamentry.imports.values import file_stem, normalised_name, plate_key
from filamentry.library import service as library

MINIMUM_SCORE = 0.35
MAXIMUM_CANDIDATES = 10
# Slicers and printers disagree a little about the same job.
DURATION_TOLERANCE = 0.05


def match_job(session: Session, hint: ExternalJobHint) -> list[MatchCandidate]:
    plates = load_requirements(session)
    payload_plates = _plates_with_payload(session, hint.payload_sha256)
    names = _plate_names(session, plates)
    candidates = []

    for plate in plates:
        score, reasons = _score(plate, hint, names[plate.plate_id])
        exact = False

        if plate.plate_id in payload_plates:
            # Two records with the same bytes are ambiguous: the owner has to choose.
            exact = len(payload_plates) == 1
            score = 1.0 if exact else max(score, 0.9)
            reasons = [
                "Identical file as printed"
                if exact
                else "Identical file, stored for more than one plate",
                *reasons,
            ]

        if score >= MINIMUM_SCORE:
            candidates.append(
                MatchCandidate(
                    plate_id=plate.plate_id,
                    slice_id=plate.slice_id,
                    revision_ids=tuple(content.revision_id for content in plate.contents),
                    score=round(score, 3),
                    exact=exact,
                    reasons=tuple(reasons),
                )
            )

    candidates.sort(key=lambda candidate: (-candidate.score, str(candidate.plate_id)))

    return candidates[:MAXIMUM_CANDIDATES]


def _plates_with_payload(session: Session, payload_sha256: str | None) -> set[UUID]:
    if payload_sha256 is None:
        return set()

    return set(
        session.scalars(
            select(Slice.plate_id)
            .join(Plate, Plate.id == Slice.plate_id)
            .where(Slice.payload_sha256 == payload_sha256.lower(), Plate.archived_at.is_(None))
        )
    )


def _plate_names(session: Session, plates: Sequence[PlateRequirement]) -> dict[UUID, set[str]]:
    """Every name a job label could echo: plate, file and model."""
    projects = session.scalars(select(SlicerProject))
    files = {project.id: project.display_name for project in projects}
    revision_ids = [content.revision_id for plate in plates for content in plate.contents]
    revisions = library.revision_refs(session, revision_ids)
    names: dict[UUID, set[str]] = {}

    for plate in plates:
        found = {plate.name}

        if plate.slicer_project_id in files:
            file_name = files[plate.slicer_project_id]
            found |= {file_name, f"{file_stem(file_name)} {plate.name}"}

        for content in plate.contents:
            if ref := revisions.get(content.revision_id):
                found |= {ref.model_name, f"{ref.model_name} {plate.name}"}

        names[plate.plate_id] = {normalised_name(name) for name in found}

    return names


def _score(
    plate: PlateRequirement, hint: ExternalJobHint, names: set[str]
) -> tuple[float, list[str]]:
    score = 0.0
    reasons = []
    label = normalised_name(hint.label) if hint.label else ""

    if label:
        similarity = max(
            (SequenceMatcher(None, label, name).ratio() for name in names if name), default=0.0
        )

        if similarity >= 0.6:
            score += 0.6 * similarity
            reasons.append("The job name looks like this plate")

    if hint.duration_s and plate.duration_s:
        difference = abs(hint.duration_s - plate.duration_s) / plate.duration_s

        if difference <= DURATION_TOLERANCE:
            score += 0.25
            reasons.append("The print time matches the estimate")

    wanted = {material.casefold() for material in hint.materials}
    known = {channel.material.casefold() for channel in plate.channels if channel.material}

    if wanted and wanted == known:
        score += 0.15
        reasons.append("The materials match")

    return score, reasons


@dataclass(frozen=True)
class ProjectCandidate:
    """A project a sliced export may come from."""

    project_id: UUID
    model_id: UUID
    display_name: str
    score: float
    reasons: tuple[str, ...]


def project_candidates(
    session: Session,
    parsed: ParsedFile,
    file_name: str,
    *,
    model_id: UUID | None = None,
    batch_project_ids: Sequence[UUID] = (),
) -> list[ProjectCandidate]:
    """Projects with matching plate numbers, plate names or file name, best first."""
    statement = select(SlicerProject)

    if model_id is not None:
        statement = statement.where(SlicerProject.model_id == model_id)

    export_ids = {plate_key(plate.slicer_plate_id) for plate in parsed.plates}
    export_names = {normalised_name(plate.name) for plate in parsed.plates if plate.name}
    candidates = []

    for project in session.scalars(statement):
        plates = list(session.scalars(select(Plate).where(Plate.project_id == project.id)))
        project_ids = {plate_key(plate.slicer_plate_id) for plate in plates}
        project_names = {normalised_name(plate.name) for plate in plates}
        score = 0.0
        reasons = []

        if export_names and export_names <= project_names:
            score += 0.5
            reasons.append("The plate names match")

        if export_ids and export_ids <= project_ids:
            score += 0.2
            reasons.append("The plate numbers fit")

        if normalised_name(project.display_name) == normalised_name(file_name):
            score += 0.3
            reasons.append("The file names match")

        if project.id in batch_project_ids:
            score += 0.2
            reasons.append("Added together with this file")

        # Plate numbers alone fit almost anything: on their own they are no candidate.
        if score > 0.2:
            candidates.append(
                ProjectCandidate(
                    project.id,
                    project.model_id,
                    project.display_name,
                    round(score, 3),
                    tuple(reasons),
                )
            )

    candidates.sort(key=lambda candidate: (-candidate.score, str(candidate.project_id)))

    return candidates[:MAXIMUM_CANDIDATES]
