"""Stand-ins for the modules that are built in parallel, seeded from the handover catalogue."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import Actor
from filamentry.ai import jobs as ai_jobs
from filamentry.ai import service
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.jobs import JobRegistry, Lane, run_next_job
from filamentry.core.settings import get_settings
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    ChannelRequirement,
    PlateContent,
    PlateQuery,
    PlateReadiness,
    PlateRequirement,
    PlateSearchResult,
)
from filamentry.library import service as library
from filamentry.library.contracts import (
    FitResult,
    LibraryQuery,
    ModelContext,
    PartContext,
    PartKind,
    PrintFact,
    PrintOutcome,
    RevisionContext,
    RevisionRef,
    SearchHit,
    TagSuggestion,
)
from filamentry.printer import service as printer
from filamentry.printer.contracts import ActiveAttempt, CameraFrame
from filamentry.spools import service as spools
from filamentry.spools.contracts import AmountState, SpoolStock

CATALOGUE = Path(__file__).resolve().parents[3] / "docs/handover/fixtures/catalogue.json"
FITS = {"fit confirmed": FitResult.FIT_CONFIRMED, "poor fit": FitResult.POOR_FIT}


def _context(entry: dict[str, Any]) -> ModelContext:
    model_id = uuid4()
    part_id = uuid4()
    last = entry.get("last_print")
    revisions = []

    for version in entry["versions"]:
        ref = RevisionRef(
            model_id,
            entry["name"],
            part_id,
            None,
            uuid4(),
            version["id"],
            FITS.get(version.get("result", ""), FitResult.UNTESTED),
        )
        prints: tuple[PrintFact, ...] = ()

        if last and last["version"] == version["id"]:
            prints = (
                PrintFact(
                    uuid4(),
                    ref.revision_id,
                    PrintOutcome(last["outcome"]),
                    copies=1,
                    copies_good=1,
                    copies_failed=0,
                    finished_at=datetime(2026, 1, 1, tzinfo=UTC),
                    material=last["material"],
                    grams=Decimal(str(last["grams"])),
                ),
            )

        revisions.append(RevisionContext(ref, version.get("note"), (), (), prints))

    return ModelContext(
        model_id,
        entry["name"],
        None,
        None,
        entry.get("origin"),
        entry.get("source_url"),
        entry.get("license"),
        None,
        tuple(entry["tags"]),
        tuple(entry["aliases"]),
        (entry["collection"],),
        (PartContext(part_id, None, 1, PartKind.NEEDED, tuple(revisions)),),
    )


class FakeLibrary:
    """Keeps the decisions the real library would keep: pending, decided and applied tags."""

    def __init__(self) -> None:
        entries = json.loads(CATALOGUE.read_text())
        self.models = {context.model_id: context for context in map(_context, entries)}
        self.by_key = {
            entry["id"]: model_id for entry, model_id in zip(entries, self.models, strict=True)
        }
        self.suggestions: dict[UUID, TagSuggestion] = {}
        self.accepted: set[UUID] = set()
        self.decisions: list[tuple[UUID, bool]] = []
        # (model, tag) pairs the owner decided on the model itself: the library keeps them so.
        self.decided: set[tuple[UUID, str]] = set()

    def model_context(self, session: Session, model_id: UUID) -> ModelContext:
        if model_id not in self.models:
            raise NotFoundError("This model does not exist.")

        return self.models[model_id]

    def search(
        self, session: Session, query: LibraryQuery, *, limit: int = 50, offset: int = 0
    ) -> tuple[list[SearchHit], int]:
        words = (query.text or "").casefold().split()
        hits = []

        for context in self.models.values():
            haystack = " ".join([context.name, *context.aliases, *context.tags]).casefold()
            matched = [word for word in words if word in haystack]
            refs = [item.ref for part in context.parts for item in part.revisions]
            confirmed = [ref for ref in refs if ref.fit is FitResult.FIT_CONFIRMED]

            if words and not matched:
                continue

            if query.fit and not confirmed:
                continue

            best = tuple((confirmed or refs)[-1:])
            hits.append(
                SearchHit(
                    context.model_id,
                    context.name,
                    float(len(matched)),
                    {"text": " ".join(matched)},
                    best,
                )
            )

        hits.sort(key=lambda hit: hit.score, reverse=True)

        return hits[offset : offset + limit], len(hits)

    def suggest_tag(self, session: Session, suggestion: TagSuggestion) -> bool:
        self.suggestions[suggestion.proposal_id] = suggestion

        return (suggestion.model_id, suggestion.tag) not in self.decided

    def decide_tag(
        self,
        session: Session,
        actor: Actor,
        proposal_id: UUID,
        *,
        accept: bool,
        spelling: str | None = None,
    ) -> None:
        self.decisions.append((proposal_id, accept))
        suggestion = self.suggestions[proposal_id]
        context = self.models[suggestion.model_id]

        if accept:
            self.accepted.add(proposal_id)
            tags = (*context.tags, spelling or suggestion.tag)
        elif proposal_id in self.accepted:
            tags = tuple(tag for tag in context.tags if tag != suggestion.tag)
        else:
            return

        self.models[context.model_id] = replace(context, tags=tags)

    def set_description(
        self,
        session: Session,
        actor: Actor,
        model_id: UUID,
        description: str,
        *,
        based_on: str | None,
    ) -> None:
        if self.models[model_id].description != based_on:
            raise ConflictError("Changed.", code="changed_since_suggested")

        self.models[model_id] = replace(self.models[model_id], description=description)

    def install(self, patch: pytest.MonkeyPatch) -> None:
        for name in ("model_context", "search", "suggest_tag", "decide_tag", "set_description"):
            patch.setattr(library, name, getattr(self, name))


def plate(
    name: str, grams: str | None, colour: str = "Black", model_id: UUID | None = None
) -> PlateRequirement:
    amount = None if grams is None else Decimal(grams)

    return PlateRequirement(
        uuid4(),
        None,
        None,
        None,
        model_id or uuid4(),
        (PlateContent(uuid4(), 1),),
        (),
        True,
        False,
        "01",
        name,
        (ChannelRequirement(1, "PETG", colour, None, amount),),
        amount,
        3600,
        Provenance.SLICER,
        False,
        None,
        PlateReadiness.ESTIMATED,
        None,
        None,
        None,
    )


def spool(label: str, available: str | None, colour: str = "Black") -> SpoolStock:
    grams = None if available is None else Decimal(available)

    return SpoolStock(
        uuid4(),
        label,
        "PETG",
        colour,
        None,
        None,
        None,
        AmountState.UNKNOWN if grams is None else AmountState.MEASURED,
        grams,
        Decimal(0),
        grams,
        None,
        Decimal(0),
    )


def install_stock(
    patch: pytest.MonkeyPatch, plates: list[PlateRequirement], stock: list[SpoolStock]
) -> None:
    def find(session: Session, query: PlateQuery) -> PlateSearchResult:
        matching = [
            item
            for item in plates
            if item.total_grams is not None
            and (query.max_grams is None or item.total_grams < query.max_grams)
        ]
        missing = [item for item in plates if item.total_grams is None]

        return PlateSearchResult(tuple(matching), tuple(missing))

    patch.setattr(imports, "find_plates", find)
    patch.setattr(imports, "plates_for_model", lambda session, model_id: plates)
    patch.setattr(spools, "list_stock", lambda session, spool_ids=None: stock)


class FakePrinter:
    """One running print and whatever picture the test puts in front of the camera."""

    def __init__(self) -> None:
        self.printer_id = uuid4()
        self.attempt = ActiveAttempt(
            uuid4(), self.printer_id, "Sleeve", None, (), None, True, None, None
        )
        self.frame: CameraFrame | None = None
        self.running = True

    def show(self, scene: str, at: datetime, key: str | None = None) -> None:
        data = f'<svg data-scene="{scene}"></svg>'.encode()
        self.frame = CameraFrame(at, None, "image/svg+xml", data, key or str(uuid4()), True)

    def install(self, patch: pytest.MonkeyPatch) -> None:
        patch.setattr(
            printer, "active_attempts", lambda session: [self.attempt] if self.running else []
        )
        patch.setattr(printer, "latest_frame", lambda session, printer_id: self.frame)
        # A printer without a clock of its own follows the real one.
        patch.setattr(printer, "present_moment", lambda session, printer_id: utc_now())
        patch.setattr(printer, "current_step_moment", lambda session, printer_id: utc_now())


def run_jobs(factory: sessionmaker[Session], lane: Lane) -> None:
    registry = JobRegistry()
    ai_jobs.register(registry)

    while run_next_job(factory, registry, lane):
        pass


def use_fake_ai(patch: pytest.MonkeyPatch) -> None:
    """A stand-in for the owner's node, with descriptions turned on: they start off."""
    patch.setitem(service.DEFAULT_CONTROLS, "summaries_enabled", True)
    patch.setenv("FILAMENTRY_AI_PROVIDER", "fake")
    # The settings may have been read before this test chose its provider.
    get_settings.cache_clear()
