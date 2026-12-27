"""What this module reads from the library beyond single calls."""

import unicodedata
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.ai.contracts import ProposalKind, ProposalStatus, ProviderKind
from filamentry.ai.models import Proposal
from filamentry.ai.providers.base import Picture
from filamentry.ai.tag_rules import PartSize, TagFacts
from filamentry.core.quantities import format_decimal
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.library import storage as library_files
from filamentry.library.contracts import (
    DerivativeKind,
    LibraryQuery,
    LibrarySort,
    ModelContext,
    SearchHit,
    SizeOrigin,
    SuggestionOrigin,
    TagState,
    TagSuggestion,
)
from filamentry.library.schemas_browse import ModelSummary
from filamentry.library.schemas_page import LibraryModelPage, RevisionCard
from filamentry.library.service import DecidedSuggestion, SuggestionOutcome

__all__ = [
    "DecidedSuggestion",
    "ModelFacts",
    "SuggestionOutcome",
    "all_models",
    "decided_tags",
    "live_models",
    "locked_tags",
    "model_facts",
    "newest_first",
    "open_tags",
    "preview_picture",
    "texts_of",
]

PAGE_SIZE = 200
_LARGEST_PICTURE = 4 * 1024 * 1024


def all_models(session: Session, query: LibraryQuery | None = None) -> Iterator[SearchHit]:
    """The whole library, page by page."""
    offset = 0

    while True:
        hits, total = library.search(
            session, query or LibraryQuery(), limit=PAGE_SIZE, offset=offset
        )
        yield from hits
        offset += PAGE_SIZE

        if not hits or offset >= total:
            return


def open_tags(session: Session, model_id: UUID | None = None) -> list[UUID]:
    """The library's tag suggestions that wait for a decision."""
    return library.open_suggestions(session, model_id)


def decided_tags(session: Session, proposal_ids: Sequence[UUID]) -> dict[UUID, DecidedSuggestion]:
    """The tag suggestions that the owner already settled in the library, by typing, removing or
    deciding that tag there."""
    return library.decided_suggestions(session, proposal_ids)


def locked_tags(session: Session, model_id: UUID) -> set[UUID]:
    """The suggestions whose tag the owner locked on the model."""
    tags = library.model_page(session, model_id).model.tags

    return {
        tag.proposal_id
        for tag in tags
        if tag.state == TagState.LOCKED and tag.proposal_id is not None
    }


# ── One model, as the suggestions see it ────────────────────────────────────────────────────────
@dataclass(frozen=True)
class ModelFacts:
    """What tag rules use, and what a suggestion is compared with later."""

    model_id: UUID
    name: str
    is_demo: bool
    own_tags_only: bool
    notes: str | None
    description: str | None
    other_names: tuple[str, ...]
    tags: tuple[str, ...]
    # Those that didn't come from a suggestion: typed or renamed by the owner, or from a file.
    own_tags: tuple[str, ...]
    # How a tag is written now, by the suggestion that it came from. Also those that still wait.
    tags_by_suggestion: Mapping[UUID, str]
    # Of every part the newest revision, with its size when that is known.
    newest_revisions: tuple[str, ...]
    rules: TagFacts

    def fingerprint(self, own_tags: Iterable[str]) -> dict[str, str]:
        """A hash per thing (``schemas_tags.ChangedSince``), never the text itself.

        ``own_tags`` is left to the caller, who knows which of them came from a suggestion.

        ASSUMPTION(tag-basis): "spool amounts and plan" (D8) are the material, colours and plates
        here. No rule and no tag of AI is based on grams or a plan. A description can say grams, so
        ``descriptions`` adds what it offers.
        """
        used = {
            "name": self.name,
            "notes": self.notes or "",
            "other_names": sorted(self.other_names),
            "revision": sorted(self.newest_revisions),
            "tags": sorted(own_tags),
            "filament_or_plan": [
                sorted(self.rules.materials),
                sorted(self.rules.colours or ()),
                self.rules.plates,
            ],
        }

        return {name: sha256(repr(value).encode()).hexdigest()[:32] for name, value in used.items()}


def live_models(session: Session, model_ids: Collection[UUID]) -> dict[UUID, ModelSummary]:
    """Without the archived ones and those that are gone."""
    return {
        one.id: one
        for one in library.model_summaries(session, list(model_ids))
        if one.archived_at is None
    }


def model_facts(session: Session, model_ids: Collection[UUID]) -> dict[UUID, ModelFacts]:
    """Without the archived ones and those that are gone.

    One model page per model: the library has no shorter way to its sizes and "Keep my own tags".
    """
    found = live_models(session, model_ids)

    return {model_id: _facts(session, one) for model_id, one in found.items()}


def _facts(session: Session, summary: ModelSummary) -> ModelFacts:
    page = library.model_page(session, summary.id)
    head = page.model
    newest = _newest_revisions(page)
    visible = [tag for tag in head.tags if tag.state != TagState.SUGGESTED]

    return ModelFacts(
        model_id=summary.id,
        name=head.name,
        is_demo=head.is_demo,
        own_tags_only=head.own_tags_only,
        notes=head.notes,
        description=head.description,
        other_names=tuple(head.other_names),
        tags=tuple(tag.tag for tag in visible),
        own_tags=tuple(tag.tag for tag in visible if tag.proposal_id is None),
        tags_by_suggestion={
            tag.proposal_id: tag.tag for tag in head.tags if tag.proposal_id is not None
        },
        newest_revisions=tuple(_as_text(card) for card in newest),
        rules=TagFacts(
            parts=tuple(_part_size(card) for card in newest),
            materials=tuple(one.material for one in summary.filaments if one.material),
            colours=_colours(summary),
            plates=_number_of_plates(session, summary.id),
        ),
    )


def _newest_revisions(page: LibraryModelPage) -> list[RevisionCard]:
    by_part: dict[UUID, RevisionCard] = {}

    for card in sorted(page.revisions, key=lambda one: (one.added_at, one.id)):
        by_part[card.part_id] = card

    return list(by_part.values())


def _as_text(card: RevisionCard) -> str:
    size = card.size.value
    sides = "" if size is None else " ".join(map(format_decimal, (size.x, size.y, size.z)))

    return f"{card.id} {sides} {card.size.origin}"


def _part_size(card: RevisionCard) -> PartSize:
    size = card.size.value

    return PartSize(
        longest_side_mm=None if size is None else max(size.x, size.y, size.z),
        is_unit_assumed=card.size.origin is SizeOrigin.ASSUMED_MM,
    )


def _colours(summary: ModelSummary) -> tuple[str, ...] | None:
    """None: not known of every filament, so nobody can count them."""
    names = [one.colour_name for one in summary.filaments]
    known = tuple(name for name in names if name)

    return known if known and len(known) == len(names) else None


def _number_of_plates(session: Session, model_id: UUID) -> int | None:
    plates = [
        plate
        for plate in imports.plates_for_model(session, model_id)
        if not plate.holds_older_version
    ]

    return len(plates) or None


def texts_of(facts: ModelFacts, context: ModelContext) -> list[str]:
    """Everything on the model that can hold a number which a tag of AI may repeat."""
    revisions = [revision for part in context.parts for revision in part.revisions]
    texts = [
        facts.name,
        facts.notes,
        facts.description,
        *facts.other_names,
        *facts.tags,
        *context.collections,
        *(part.name for part in context.parts),
        *(revision.ref.revision_label for revision in revisions),
        *(revision.notes for revision in revisions),
        *(name for revision in revisions for name in revision.file_names),
        *(
            f"{format_decimal(part.longest_side_mm)} mm"
            for part in facts.rules.parts
            if part.longest_side_mm is not None
        ),
        f"{facts.rules.plates} plates" if facts.rules.plates else None,
    ]

    return [text for text in texts if text]


def model_data(context: ModelContext) -> dict[str, Any]:
    """What a model gets to see about one model: no ids, links or host paths."""
    return {
        "name": context.name,
        "description": context.description,
        "notes": context.notes,
        "tags": list(context.tags),
        "aliases": list(context.aliases),
        "collections": list(context.collections),
        "parts": [
            {
                "name": part.name,
                "quantity": part.quantity,
                "revisions": [
                    {
                        "label": revision.ref.revision_label,
                        "fit": str(revision.ref.fit),
                        "notes": revision.notes,
                        "files": list(revision.file_names),
                        "sizes": [
                            {
                                "x": str(size.size_x),
                                "y": str(size.size_y),
                                "z": str(size.size_z),
                                "unit": size.unit,
                            }
                            for size in revision.geometry
                        ],
                        "prints": [
                            {"outcome": str(fact.outcome), "material": fact.material}
                            for fact in revision.prints
                        ],
                    }
                    for revision in part.revisions
                ],
            }
            for part in context.parts
        ],
        "prints_with_unknown_parts": [
            {"outcome": str(unknown.outcome), "material": unknown.material}
            for unknown in context.prints_with_unknown_contents
        ],
    }


def input_references(context: ModelContext) -> dict[str, Any]:
    data = model_data(context)

    return {
        "model_id": str(context.model_id),
        "revision_ids": [
            str(revision.ref.revision_id) for part in context.parts for revision in part.revisions
        ],
        "fields": sorted(name for name, value in data.items() if value),
    }


def preview_picture(session: Session, model_id: UUID) -> Picture | None:
    """The small picture of the library. None: there is none, or it can't be read."""
    summary = live_models(session, [model_id]).get(model_id)

    if summary is None or summary.preview_file_id is None:
        return None

    derived = library.get_derivative(session, summary.preview_file_id, DerivativeKind.THUMBNAIL)

    if derived is None:
        return None

    try:
        data = library_files.derived_path(derived.path).read_bytes()
    except OSError, ValueError:
        return None

    return Picture(derived.media_type, data) if len(data) <= _LARGEST_PICTURE else None


def newest_first(session: Session) -> list[UUID]:
    """Every model that isn't archived, the one that was added last first."""
    return [hit.model_id for hit in all_models(session, LibraryQuery(sort=LibrarySort.ADDED))]


def is_being_added(session: Session, model_id: UUID) -> bool:
    """Whether one of its files is still being read."""
    return imports.model_facts(session, [model_id])[model_id].is_being_added


# ── What the older proposals compare with ───────────────────────────────────────────────────────
def normalise(kind: ProposalKind, text: str) -> str:
    """ "25 mm" and "25mm" are the same tag, and so are "étui" and "etui"; other text only ignores
    case and spacing."""
    if kind is not ProposalKind.TAG:
        return " ".join(text.casefold().split())

    letters = unicodedata.normalize("NFKD", text.casefold())

    return "".join("".join(one for one in letters if not unicodedata.combining(one)).split())


def existing_tag(context: ModelContext, tag: str) -> str | None:
    """How this tag is written on the model, or None when it isn't there."""
    wanted = normalise(ProposalKind.TAG, tag)

    return next((one for one in context.tags if normalise(ProposalKind.TAG, one) == wanted), None)


def has_tag(context: ModelContext, tag: str) -> bool:
    return existing_tag(context, tag) is not None


def accepted_summary(session: Session, model_id: UUID) -> Proposal | None:
    return session.execute(
        select(Proposal)
        .where(
            Proposal.model_id == model_id,
            Proposal.kind == ProposalKind.SUMMARY,
            Proposal.status == ProposalStatus.ACCEPTED,
        )
        .order_by(Proposal.decided_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def current_value(session: Session, kind: ProposalKind, context: ModelContext) -> dict[str, Any]:
    if kind is ProposalKind.DESCRIPTION:
        return {"text": context.description}

    summary = accepted_summary(session, context.model_id)

    return {"text": summary.accepted_value["text"] if summary and summary.accepted_value else None}


def tag_suggestion(
    provider_kind: str, model_id: UUID, tag: str, evidence: dict[str, Any], proposal_id: UUID
) -> TagSuggestion:
    sample = provider_kind == ProviderKind.FAKE

    return TagSuggestion(
        origin=SuggestionOrigin.SAMPLE_AI if sample else SuggestionOrigin.AI,
        model_id=model_id,
        tag=tag,
        evidence=evidence,
        proposal_id=proposal_id,
    )
