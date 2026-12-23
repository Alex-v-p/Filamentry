"""The closed list of things a question can lead to.

Every tool is a deterministic function over the modules' public services. There is deliberately no
tool that changes anything, controls a printer, runs a command or writes SQL. A tool that would
queue work is marked ``needs_confirmation`` and only describes what the owner can confirm.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import islice
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from filamentry.ai import detection_status, library_port, spool_fit
from filamentry.ai.answers import (
    Answer,
    Comparison,
    LibraryFilter,
    ModelChoice,
    ModelHit,
    PlateAnswer,
    PlateFilter,
    PrintCheck,
    PrintEvidence,
    RevisionComparison,
    RevisionEvidence,
)
from filamentry.core.clock import utc_now
from filamentry.imports import service as imports
from filamentry.imports.contracts import PlateQuery, PlateRequirement
from filamentry.library import service as library
from filamentry.library.contracts import (
    FitResult,
    LibraryQuery,
    ModelContext,
    PartContext,
    RevisionContext,
)
from filamentry.printer import service as printer
from filamentry.spools import service as spools

RESULT_LIMIT = 10
EVIDENCE_LIMIT = 5


class Access(StrEnum):
    READ = "read"
    NEEDS_CONFIRMATION = "needs_confirmation"


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(ToolArgs):
    pass


class SearchArgs(ToolArgs):
    text: str | None = None
    tags: list[str] = []
    collection: str | None = None
    material: str | None = None
    colour_name: str | None = None
    fit: FitResult | None = None
    favourites_only: bool = False


class PlateArgs(PlateFilter, ToolArgs):
    pass


class ModelArgs(ToolArgs):
    model_text: str | None = None  # how the owner named the model, if he did


@dataclass(frozen=True)
class Asked:
    """What the owner was looking at when he asked."""

    model_id: UUID | None = None


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args_type: type[ToolArgs]
    access: Access
    run: Callable[[Session, Any, Asked], Answer]


def _answer(intent: str, **values: Any) -> Answer:
    return Answer(mode="ai", intent=intent, **values)


def _part_name(context: ModelContext, part: PartContext) -> str | None:
    """Parts are only mentioned when a model has more than one."""
    return part.name if len(context.parts) > 1 else None


def _revision_evidence(
    context: ModelContext, part: PartContext, revision: RevisionContext
) -> dict[str, Any]:
    return {
        "part_name": _part_name(context, part),
        "revision_id": revision.ref.revision_id,
        "label": revision.ref.revision_label,
        "fit": revision.ref.fit,
        "notes": revision.notes,
    }


def model_hits(session: Session, query: LibraryQuery) -> tuple[list[ModelHit], int]:
    hits, total = library.search(session, query, limit=RESULT_LIMIT)
    results = []

    for position, hit in enumerate(hits):
        notes: dict[UUID, str | None] = {}

        # Past notes are evidence; reading them for the first few results is enough.
        if position < EVIDENCE_LIMIT:
            context = library.model_context(session, hit.model_id)
            notes = {
                revision.ref.revision_id: revision.notes
                for part in context.parts
                for revision in part.revisions
            }

        several = len(hit.best_revisions) > 1
        results.append(
            ModelHit(
                model_id=hit.model_id,
                name=hit.model_name,
                matched=hit.matched,
                best_revisions=[
                    RevisionEvidence(
                        part_name=ref.part_name if several else None,
                        revision_id=ref.revision_id,
                        label=ref.revision_label,
                        fit=ref.fit,
                        notes=notes.get(ref.revision_id),
                    )
                    for ref in hit.best_revisions
                ],
            )
        )

    return results, total


def search_library(session: Session, args: SearchArgs, asked: Asked) -> Answer:
    filters = LibraryFilter(**args.model_dump())
    models, total = model_hits(session, filters.query())
    gaps = []

    if not models:
        gaps.append("Nothing in the library matches these filters.")
    elif total > len(models):
        gaps.append(f"Showing the first {len(models)} of {total} matches.")

    return _answer("search_library", library_filter=filters, models=models, gaps=gaps)


def _plate_answer(plate: PlateRequirement) -> PlateAnswer:
    known = [channel.grams for channel in plate.channels if channel.grams is not None]
    complete = bool(plate.channels) and len(known) == len(plate.channels)

    return PlateAnswer(
        plate_id=plate.plate_id,
        model_id=plate.model_id,
        name=plate.name,
        copies=(
            sum(content.copies for content in plate.contents) if plate.contents_known else None
        ),
        grams=plate.total_grams,
        # The margin is per channel, so it needs every channel's grams.
        reserve_g=sum(map(spool_fit.with_margin, known)) if complete else None,
        duration_s=plate.duration_s,
        estimate_stale=plate.estimate_stale,
        printer_model=plate.printer_model,
        nozzle_mm=None if plate.nozzle_mm is None else str(plate.nozzle_mm),
    )


def find_plates(session: Session, args: PlateArgs, asked: Asked) -> Answer:
    filters = PlateFilter(**args.model_dump())
    result = imports.find_plates(session, PlateQuery(**filters.model_dump()))
    gaps = []

    if result.missing_estimate:
        gaps.append(
            f"{len(result.missing_estimate)} plate(s) have no estimate; they are listed apart."
        )

    if not result.matching:
        gaps.append("No plate with a known estimate is within these limits.")

    return _answer(
        "find_plates",
        plate_filter=filters,
        plates=[_plate_answer(plate) for plate in result.matching],
        plates_missing_estimate=[_plate_answer(plate) for plate in result.missing_estimate],
        gaps=gaps,
    )


def _named_models(session: Session, model_text: str | None, asked: Asked) -> list[UUID]:
    if asked.model_id:
        return [asked.model_id]

    if model_text:
        hits, _ = library.search(session, LibraryQuery(text=model_text), limit=1)
        return [hit.model_id for hit in hits]

    return []


def _sizes(revision: RevisionContext) -> list[str]:
    return [
        f"{size.size_x:f} × {size.size_y:f} × {size.size_z:f} {size.unit or '(unit unknown)'}"
        for size in revision.geometry
    ]


def _changes(before: RevisionContext | None, after: RevisionContext) -> list[str]:
    if before is None:
        return []

    changes = []

    if after.notes and after.notes != before.notes:
        changes.append(f"Note: {after.notes}")

    if _sizes(before) and _sizes(after) and _sizes(before) != _sizes(after):
        changes.append(f"Size: {', '.join(_sizes(before))} → {', '.join(_sizes(after))}")

    materials = [
        sorted({fact.material for fact in revision.prints if fact.material})
        for revision in (before, after)
    ]

    if all(materials) and materials[0] != materials[1]:
        changes.append(f"Material: {', '.join(materials[0])} → {', '.join(materials[1])}")

    return changes


def _comparison(context: ModelContext, part: PartContext) -> Comparison:
    previous: list[RevisionContext | None] = [None, *part.revisions]
    revisions = [
        RevisionComparison(
            **_revision_evidence(context, part, revision),
            prints=[
                PrintEvidence(
                    outcome=fact.outcome,
                    material=fact.material,
                    grams=fact.grams,
                    finished_at=fact.finished_at,
                )
                for fact in revision.prints
            ],
            sizes=_sizes(revision),
            changes=_changes(before, revision),
        )
        for before, revision in zip(previous, part.revisions, strict=False)
    ]

    return Comparison(
        model_id=context.model_id,
        model_name=context.name,
        part_name=_part_name(context, part),
        revisions=revisions,
    )


def compare_versions(session: Session, args: ModelArgs, asked: Asked) -> Answer:
    model_ids = _named_models(session, args.model_text, asked)
    gaps = []

    if not model_ids and not args.model_text:
        confirmed, _ = library.search(
            session, LibraryQuery(fit=FitResult.FIT_CONFIRMED), limit=EVIDENCE_LIMIT
        )
        model_ids = [hit.model_id for hit in confirmed]
        gaps.append("No model was named: showing models with a confirmed fit and several versions.")

    comparisons = []

    for model_id in model_ids:
        context = library.model_context(session, model_id)

        for part in context.parts:
            if len(part.revisions) < 2:
                continue

            comparisons.append(_comparison(context, part))

            if not any(item.ref.fit is FitResult.FIT_CONFIRMED for item in part.revisions):
                gaps.append(f"{context.name}: no version has a confirmed fit yet.")

            if any(not item.prints for item in part.revisions):
                gaps.append(f"{context.name}: not every version has a recorded print.")

    if not comparisons:
        gaps.append("No model with two versions to compare was found.")

    return _answer("compare_versions", comparisons=comparisons, gaps=gaps)


def explain_spool_fit(session: Session, args: ModelArgs, asked: Asked) -> Answer:
    model_ids = _named_models(session, args.model_text, asked)

    if not model_ids:
        return _answer(
            "explain_spool_fit",
            gaps=["Which job? Ask from the model's page, or name the model in the question."],
        )

    plates = [
        plate for model_id in model_ids for plate in imports.plates_for_model(session, model_id)
    ]
    shortfalls, gaps = spool_fit.check(plates, spools.list_stock(session))

    if not plates:
        gaps.append("This model has no plates yet.")
    elif not shortfalls:
        gaps.append(
            "Every plate with a known estimate fits on a single spool. Time windows and order "
            "are the planner's to explain."
        )

    return _answer(
        "explain_spool_fit",
        plates=[_plate_answer(plate) for plate in plates],
        shortfalls=shortfalls,
        gaps=gaps,
    )


def print_status(session: Session, args: NoArgs, asked: Asked) -> Answer:
    checks = []
    gaps = ["Errors reported by the printer itself are listed in the alerts inbox."]

    for attempt in printer.active_attempts(session):
        frame = printer.latest_frame(session, attempt.printer_id)
        coverage = detection_status.coverage(session, attempt.attempt_id)
        stale_after_s = detection_status.stale_after_s(session)
        is_old = (
            frame is not None and (utc_now() - frame.received_at).total_seconds() > stale_after_s
        )

        if frame is None:
            gaps.append(
                "No camera picture: the print was not checked by eye. The stream may be out."
            )
        elif is_old:
            gaps.append("The newest camera picture is old; the stream may be interrupted.")

        checks.append(
            PrintCheck(
                attempt_id=attempt.attempt_id,
                printer_id=attempt.printer_id,
                label=attempt.label,
                frame_at=frame.received_at if frame else None,
                frame_is_old=is_old,
                detector=coverage.verdict,
                checked_samples=coverage.checked,
                expected_samples=coverage.expected,
                possible_issues=coverage.possible_issues,
            )
        )

    if not checks:
        gaps.append("No print is known to be running. That says nothing else about the printer.")

    return _answer("print_status", print_checks=checks, gaps=gaps)


def suggest_tags(session: Session, args: ModelArgs, asked: Asked) -> Answer:
    model_ids: Sequence[UUID] = _named_models(session, args.model_text, asked)

    if not model_ids:
        untagged = (
            hit.model_id
            for hit in library_port.all_models(session)
            if not library.model_context(session, hit.model_id).tags
        )
        model_ids = list(islice(untagged, RESULT_LIMIT * 2))

    choices = [
        ModelChoice(model_id=model_id, name=library.model_context(session, model_id).name)
        for model_id in model_ids
    ]
    gaps = [] if choices else ["Every model already has tags. Open one to ask for more."]

    return _answer("suggest_tags", needs_confirmation=bool(choices), suggest_for=choices, gaps=gaps)


TOOLS: dict[str, Tool] = {
    tool.name: tool
    for tool in (
        Tool(
            "search_library",
            "Find models by name, alias, note, tag, collection, material or colour.",
            SearchArgs,
            Access.READ,
            search_library,
        ),
        Tool(
            "find_plates",
            "Find printable plates within a material, colour, gram or duration limit.",
            PlateArgs,
            Access.READ,
            find_plates,
        ),
        Tool(
            "compare_versions",
            "Which version of a design fit, and what changed between versions.",
            ModelArgs,
            Access.READ,
            compare_versions,
        ),
        Tool(
            "explain_spool_fit",
            "Why a job does not fit on the remaining spools.",
            ModelArgs,
            Access.READ,
            explain_spool_fit,
        ),
        Tool(
            "print_status",
            "Whether something looks wrong with the print that is running.",
            NoArgs,
            Access.READ,
            print_status,
        ),
        Tool(
            "suggest_tags",
            "Suggest tags for new or untagged models. The owner confirms before it runs.",
            ModelArgs,
            Access.NEEDS_CONFIRMATION,
            suggest_tags,
        ),
    )
}
