"""Storing what the AI came up with as suggestions that wait for the owner.

What he already decided, or already has, is not suggested again.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.ai import tag_closing
from filamentry.ai.contracts import (
    ProposalKind,
    ProposalStatus,
    SuggestionMaker,
    SuggestionState,
)
from filamentry.ai.library_port import (
    ModelFacts,
    current_value,
    has_tag,
    normalise,
    tag_suggestion,
)
from filamentry.ai.models import Proposal, Run, Suggestion
from filamentry.ai.named_places import has_only_known_numbers
from filamentry.ai.tag_rules import RuleTag, rule_tags
from filamentry.core.clock import utc_now
from filamentry.core.ids import new_id
from filamentry.core.quantities import format_decimal
from filamentry.library import service as library
from filamentry.library.contracts import ModelContext
from filamentry.library.deletion import ModelDeleted


def _already_decided(session: Session, model_id: UUID, kind: ProposalKind, key: str) -> bool:
    query = select(Proposal.id).where(
        Proposal.model_id == model_id, Proposal.kind == kind, Proposal.normalised == key
    )

    # A text that only made way for a newer one may be suggested again. A tag that was overtaken
    # is the owner's own: once he removes it, no other spelling of it may come back.
    if kind is not ProposalKind.TAG:
        query = query.where(Proposal.status != ProposalStatus.SUPERSEDED)

    return session.execute(query.limit(1)).scalar_one_or_none() is not None


def propose(
    session: Session,
    run: Run,
    context: ModelContext,
    kind: ProposalKind,
    text: str,
    evidence: dict[str, Any],
) -> Proposal | None:
    """Stores one suggestion, or None when there is nothing new to decide.

    The caller writes the history: one entry for everything its run came up with.
    """
    text = text.strip()
    key = normalise(kind, text)

    if not text or _already_decided(session, context.model_id, kind, key):
        return None

    if kind is ProposalKind.TAG:
        if has_tag(context, text):
            return None

        based_on: dict[str, Any] = {"present": False}
        value = {"tag": text}
    else:
        based_on = current_value(session, kind, context)
        value = {"text": text}

        if based_on["text"] == text:
            return None

        # Only the newest text waits; an older pending one would be a stale choice.
        for older in session.execute(
            select(Proposal).where(
                Proposal.model_id == context.model_id,
                Proposal.kind == kind,
                Proposal.status == ProposalStatus.PENDING,
            )
        ).scalars():
            older.status = ProposalStatus.SUPERSEDED

        session.flush()

    proposal_id = new_id()
    created = session.execute(
        insert(Proposal)
        .values(
            id=proposal_id,
            run_id=run.id,
            kind=kind,
            model_id=context.model_id,
            model_name=context.name,
            value=value,
            normalised=key,
            based_on=based_on,
            evidence=evidence,
            provider_kind=run.provider_kind,
            model_version=run.model_name,
            sample=run.sample,
            status=ProposalStatus.PENDING,
            automatic=False,
            library_proposal_id=proposal_id if kind is ProposalKind.TAG else None,
            correlation_id=run.correlation_id,
            version=1,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        .on_conflict_do_nothing()
        .returning(Proposal.id)
    ).scalar_one_or_none()

    if created is None:
        return None

    if kind is ProposalKind.TAG:
        is_open = library.suggest_tag(
            session,
            tag_suggestion(run.provider_kind, context.model_id, text, evidence, proposal_id),
        )

        # The owner refused or removed this tag on the model itself: nothing may wait for him.
        if not is_open:
            session.execute(delete(Proposal).where(Proposal.id == proposal_id))

            return None

    return session.get_one(Proposal, proposal_id)


# ── Suggested tags (``Suggestion``) ─────────────────────────────────────────────────────────────
def tag_key(tag: str) -> str:
    return normalise(ProposalKind.TAG, tag)


def suggestions_of(
    session: Session, model_ids: Sequence[UUID]
) -> Mapping[UUID, Sequence[Suggestion]]:
    """Every one there ever was, per model, the newest first."""
    by_model: dict[UUID, list[Suggestion]] = {model_id: [] for model_id in model_ids}

    for row in session.scalars(
        select(Suggestion)
        .where(Suggestion.model_id.in_(model_ids))
        .order_by(Suggestion.created_at.desc(), Suggestion.id.desc())
    ):
        by_model[row.model_id].append(row)

    return by_model


def present_fingerprint(facts: ModelFacts, rows: Sequence[Suggestion]) -> dict[str, str]:
    """What a suggestion made now is based on. ``rows`` are all suggestions of this model.

    A tag that came from a suggestion is no change of the model (D8, "Older data"); one that the
    owner renamed, merged or took off again himself is.
    """
    from_suggestions = set()
    renamed = set()
    gone = set()
    present = {tag_key(tag) for tag in facts.tags}

    for row in rows:
        if row.existing_tag is not None:
            continue

        if row.state == SuggestionState.CHANGED:
            from_suggestions.add(tag_key(row.changed_to or row.tag))
        elif row.state == SuggestionState.ACCEPTED:
            label = (
                facts.tags_by_suggestion.get(row.library_proposal_id)
                if row.library_proposal_id
                else None
            )

            if label is not None and not library.is_same_tag(label, row.tag):
                renamed.add(tag_key(label))
                continue

            from_suggestions.add(row.normalised)

            # Merged into a tag that the model had too, or removed.
            if label is None and row.normalised not in present:
                gone.add(f"removed {row.normalised}")

    typed = {tag_key(tag) for tag in facts.own_tags} - from_suggestions
    removed = {
        f"removed {row.normalised}"
        for row in rows
        if tag_closing.notes_of(row).get(tag_closing.REMOVED_BY_HAND)
    }

    return facts.fingerprint(typed | renamed | removed | gone)


@dataclass(frozen=True)
class _New:
    tag: str
    maker: SuggestionMaker
    reason: dict[str, Any]
    fingerprint: dict[str, str]
    run: Run | None = None


def _add(session: Session, facts: ModelFacts, new: _New) -> Suggestion | None:
    """None when the model has the tag, or the owner decided about it before."""
    key = tag_key(new.tag)

    if any(tag_key(tag) == key for tag in facts.tags):
        return None

    earlier = suggestions_of(session, [facts.model_id])[facts.model_id]
    same = [row for row in earlier if row.normalised == key]

    if any(row.state not in (SuggestionState.REPLACED, SuggestionState.DROPPED) for row in same):
        return None

    row = Suggestion(
        id=new_id(),
        model_id=facts.model_id,
        maker=new.maker,
        state=SuggestionState.OPEN,
        tag=new.tag,
        normalised=key,
        reason=new.reason,
        run_id=new.run.id if new.run else None,
        fingerprint=new.fingerprint,
        sample=new.run is not None and new.run.sample,
        is_automatic=False,
        is_kept=False,
        changed_to=None,
        existing_tag=None,
        library_proposal_id=new_id(),
        decided_at=None,
        created_at=utc_now(),
    )
    session.add(row)
    session.flush()

    if tag_closing.register(session, row):
        return row

    # The library keeps every refusal. Only one that he allowed again since doesn't count.
    if not same or not tag_closing.notes_of(same[0]).get(tag_closing.ALLOWED):
        session.delete(row)
        session.flush()

        return None

    tag_closing.note(row, **{tag_closing.ALLOWED: True})
    session.flush()

    return row


def _open_by_key(session: Session, model_id: UUID, maker: SuggestionMaker) -> dict[str, Suggestion]:
    rows = session.scalars(
        select(Suggestion).where(
            Suggestion.model_id == model_id,
            Suggestion.maker == maker,
            Suggestion.state == SuggestionState.OPEN,
        )
    )

    return {row.normalised: row for row in rows}


def store_tags_of_ai(
    session: Session,
    run: Run,
    facts: ModelFacts,
    fingerprint: dict[str, str],
    suggested: Sequence[tuple[str, dict[str, Any]]],
    known_texts: Sequence[str],
) -> tuple[list[Suggestion], list[Suggestion]]:
    """Replaces the open AI suggestions of this model by these tags with their reasons.

    Returns those that are new, and those that said the same before. The caller holds
    ``lock_models``, and writes the history.
    """
    if facts.own_tags_only:
        return [], []

    from_rules = _open_by_key(session, facts.model_id, SuggestionMaker.RULE)
    waiting = _open_by_key(session, facts.model_id, SuggestionMaker.AI)
    wanted: dict[str, tuple[str, dict[str, Any]]] = {}

    for tag, reason in suggested:
        tag = " ".join(tag.split())
        key = tag_key(tag)

        # A number that isn't on the model is made up, also in words.
        if key and key not in from_rules and has_only_known_numbers(tag, known_texts):
            wanted.setdefault(key, (tag, reason))

    for key, row in waiting.items():
        if key in wanted:
            row.state = SuggestionState.REPLACED
            row.decided_at = utc_now()
        else:
            tag_closing.take_back(session, row, SuggestionState.REPLACED)

    session.flush()
    new: list[Suggestion] = []
    again: list[Suggestion] = []

    for key, (tag, reason) in wanted.items():
        created = _add(session, facts, _New(tag, SuggestionMaker.AI, reason, fingerprint, run))

        if created is not None:
            (again if key in waiting else new).append(created)

    return new, again


def suggest_by_rules(
    session: Session, facts: ModelFacts, fingerprint: dict[str, str]
) -> list[Suggestion]:
    """Works out the rules again, without AI. Returns what is new.

    A rule stays before AI that says the same. The caller holds ``lock_models``. The library writes
    the history of what a rule suggests.
    """
    if facts.own_tags_only:
        return []

    waiting = _open_by_key(session, facts.model_id, SuggestionMaker.RULE)
    from_ai = _open_by_key(session, facts.model_id, SuggestionMaker.AI)
    wanted = {tag_key(found.tag): found for found in rule_tags(facts.rules)}
    created = []

    for key, row in waiting.items():
        if key not in wanted:
            tag_closing.take_back(session, row, SuggestionState.REPLACED)

    for key, found in wanted.items():
        reason = _reason_of(found)

        if key in waiting:
            row = waiting[key]
            row.reason = {**reason, "notes": tag_closing.notes_of(row)}
            row.fingerprint = fingerprint
            continue

        if key in from_ai:
            from_ai[key].state = SuggestionState.REPLACED
            from_ai[key].decided_at = utc_now()
            session.flush()

        new = _add(session, facts, _New(found.tag, SuggestionMaker.RULE, reason, fingerprint))

        if new is not None:
            created.append(new)

    session.flush()

    return created


def _reason_of(found: RuleTag) -> dict[str, Any]:
    side = found.longest_side_mm

    return {
        "code": str(found.reason),
        "tag": found.tag,
        "longest_side_mm": None if side is None else format_decimal(side),
        "is_unit_assumed": found.is_unit_assumed,
        "colours": list(found.colours),
        "plates": found.plates,
    }


def record_sample_tag(
    session: Session,
    model_id: UUID,
    tag: str,
    *,
    library_proposal_id: UUID,
    reason: dict[str, Any],
    fingerprint: dict[str, str],
) -> None:
    """A suggestion that came with the demo data, which the library already has. Loading the demo
    again changes nothing."""
    known = select(Suggestion.id).where(Suggestion.library_proposal_id == library_proposal_id)

    if session.scalar(known) is not None:
        return

    session.add(
        Suggestion(
            id=new_id(),
            model_id=model_id,
            maker=SuggestionMaker.AI,
            state=SuggestionState.OPEN,
            tag=tag,
            normalised=tag_key(tag),
            reason=reason,
            run_id=None,
            fingerprint=fingerprint,
            sample=True,
            is_automatic=False,
            is_kept=False,
            changed_to=None,
            existing_tag=None,
            library_proposal_id=library_proposal_id,
            decided_at=None,
            created_at=utc_now(),
        )
    )
    session.flush()


def model_deleted(session: Session, event: ModelDeleted) -> None:
    """A listener (``modules.py``). The history keeps what it wrote."""
    session.execute(delete(Suggestion).where(Suggestion.model_id == event.model_id))
    session.execute(delete(Proposal).where(Proposal.model_id == event.model_id))
