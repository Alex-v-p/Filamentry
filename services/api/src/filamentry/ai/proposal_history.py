"""The history entries about suggestions: one per run that suggested, one per decision.

The library writes nothing about tags and descriptions that came from AI, so these entries also
carry its values: what the owner changes there later ends the undo here, and the other way round.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    APP,
    NO_UNDO,
    ActivityEntry,
    ActivityEvent,
    ActivityFilter,
    ActivityOutcome,
    Actor,
    ActorType,
    LinkedItem,
    UndoAvailability,
)
from filamentry.activity.sentences import change
from filamentry.ai import history, history_text
from filamentry.ai.contracts import Feature, ProposalKind
from filamentry.ai.history_text import Words
from filamentry.ai.models import Proposal, Run, RunItem, Suggestion
from filamentry.library import service as library

_FEATURE = {
    ProposalKind.TAG: Feature.TAGS,
    ProposalKind.SUMMARY: Feature.SUMMARIES,
    ProposalKind.DESCRIPTION: Feature.SUMMARIES,
}


@dataclass(frozen=True)
class AiTag:
    """A suggested tag of AI with what the entries need of its run, shaped like a ``Proposal``."""

    id: UUID
    # Of this round: a suggestion that was taken back and accepted again has two entries.
    round_id: UUID
    run_id: UUID | None  # None: it came with the demo data
    model_id: UUID
    correlation_id: str | None
    model_version: str | None
    sample: bool
    automatic: bool
    existing_tag: str | None
    value: dict[str, str]
    evidence: dict[str, Any]
    kind: str = ProposalKind.TAG
    model_name: str | None = None
    based_on: dict[str, Any] = field(default_factory=dict)


type _Decided = Proposal | AiTag


def ai_tag(session: Session, row: Suggestion) -> AiTag:
    run = session.get(Run, row.run_id) if row.run_id else None

    return AiTag(
        id=row.id,
        round_id=row.library_proposal_id or row.id,
        run_id=row.run_id,
        model_id=row.model_id,
        correlation_id=run.correlation_id if run else None,
        model_version=run.model_name if run else None,
        sample=row.sample,
        automatic=row.is_automatic,
        existing_tag=row.existing_tag,
        value={"tag": row.tag},
        evidence={"fields": row.reason.get("fields", [])},
    )


def _facts_about_run(proposal: _Decided) -> dict[str, Any]:
    return {
        "capability": proposal.kind,
        "model": proposal.model_version,
        "sample": proposal.sample,
        "automatic": proposal.automatic,
        "proposal_id": str(proposal.id),
        "run_id": str(proposal.run_id) if proposal.run_id else None,
        "references": proposal.evidence,
    }


def _run_items(proposal: _Decided) -> tuple[LinkedItem, ...]:
    if proposal.run_id is None:
        return ()

    return (history.run_item(proposal.run_id, _FEATURE[ProposalKind(proposal.kind)]),)


def _model(session: Session, proposal: _Decided) -> LinkedItem:
    assert proposal.model_id is not None  # noqa: S101 - only proposed filters have no model

    return history.model_item(session, proposal.model_id, proposal.model_name)


def _named_model(session: Session, proposal: _Decided, model: LinkedItem) -> LinkedItem | None:
    """The model when a step has to name it: the title of its group only has a number then."""
    if proposal.run_id is None or proposal.correlation_id is None:
        return model

    is_for_several = _models_of_run(session, proposal.run_id) > 1 or history.is_for_several_models(
        session, proposal.correlation_id
    )

    return model if is_for_several else None


def _models_of_run(session: Session, run_id: UUID) -> int:
    statement = select(func.count()).select_from(RunItem).where(RunItem.run_id == run_id)

    return session.scalar(statement) or 0


def _round_of(proposal: _Decided) -> str:
    """A decision that was undone and taken again is another entry."""
    if isinstance(proposal, AiTag):
        return str(proposal.round_id)

    return f"{proposal.id}:{proposal.decided_at}"


def _record(
    session: Session,
    actor: Actor,
    action: str,
    proposal: _Decided,
    words: Words,
    *,
    model: LinkedItem,
    changes: dict[str, Any] | None = None,
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
    changed_values: Sequence[str] = (),
    can_undo: bool = False,
) -> UUID:
    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type=model.kind,
            target_id=model.id,
            target_label=model.name,
            sentence=words.sentence,
            detail=words.detail,
            items=(history.with_own_words(actor.type, model, words), *_run_items(proposal)),
            changes=changes or {},
            facts={"proposal_id": str(proposal.id), "kind": proposal.kind},
            outcome=outcome,
            ai=_facts_about_run(proposal),
            undo=history.while_unchanged(changed_values) if can_undo else NO_UNDO,
            ends_undo=history.changed(changed_values),
            dedupe_key=f"{action}:{_round_of(proposal)}",
        ),
    )


# --- Suggested ----------------------------------------------------------------------------------


def suggested(session: Session, run: Run, waiting: Sequence[_Decided]) -> None:
    """Everything one run left for the owner to decide about one model, as one entry."""
    if not waiting:
        return

    tags = [one.value["tag"] for one in waiting if one.kind == ProposalKind.TAG]
    fields = [field for one in waiting for field in one.evidence.get("fields", ())]
    model = _model(session, waiting[0])
    named = _named_model(session, waiting[0], model)
    words = (
        history_text.tags_suggested(tags, fields, named)
        if tags
        else history_text.description_suggested(fields, named)
    )
    actor = Actor(ActorType.AI, run.model_name or run.provider_kind)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="ai.proposal_proposed",
            target_type=model.kind,
            target_id=model.id,
            target_label=model.name,
            sentence=words.sentence,
            detail=words.detail,
            items=(
                history.with_own_words(actor.type, model, words),
                history.run_item(run.id, Feature(run.feature)),
            ),
            facts={"proposal_ids": [str(one.id) for one in waiting]},
            outcome=ActivityOutcome.PROPOSED,
            ai=history.run_facts(run),
            dedupe_key=f"ai.proposal_proposed:{run.id}:{model.id}",
        ),
    )


# --- Tags ---------------------------------------------------------------------------------------


def _as_written(tags: Sequence[str], tag: str) -> str:
    """As the library writes this tag, for example without double spaces."""
    return next((one for one in tags if library.is_same_tag(one, tag)), tag)


def tag_accepted(session: Session, actor: Actor, proposal: _Decided, tag: str) -> None:
    """Call it when the tag is on the model."""
    model = _model(session, proposal)
    after = library.model_context(session, model.id).tags
    label = _as_written(after, tag)
    before = [one for one in after if one != label]
    suggested_tag = proposal.value["tag"]
    changed_values = [library.tag_value(model.id, label)]
    named = _named_model(session, proposal, model)

    if proposal.automatic:
        fields = proposal.evidence.get("fields", ())
        words = history_text.tag_added_by_ai(model, label, fields)
    elif library.is_same_tag(label, suggested_tag):
        words = history_text.tag_accepted(label, named)
    else:
        words = history_text.tag_changed_and_accepted(label, suggested_tag, named)
        # The suggested one was turned down in the same step.
        changed_values.append(library.tag_value(model.id, suggested_tag))

    _record(
        session,
        actor,
        "ai.proposal_accepted",
        proposal,
        words,
        model=model,
        changes={"tags": change(before, list(after))},
        changed_values=changed_values,
        # What the owner accepted is changed on the model (D9, "AI, about Models"). The undo in the
        # message after accepting is an action of this module: ``tag_undone``.
        can_undo=proposal.automatic,
    )

    # What AI added by itself is one entry (D9, "A tag that AI added by itself").
    if not proposal.automatic:
        _record_added(session, proposal, model, history_text.tag_added(label, named))


def tag_was_there(
    session: Session, actor: Actor, proposal: _Decided, tag: str, *, is_edited: bool
) -> None:
    """Accepted, while the model had the tag already: nothing was added, so nothing to undo.

    ``is_edited``: the owner made another tag of the suggested one, which is turned down.
    """
    assert proposal.existing_tag is not None  # noqa: S101 - the caller found it on the model
    model = _model(session, proposal)
    named = _named_model(session, proposal, model)
    suggested_tag = proposal.value["tag"]
    changed_values = []

    if not is_edited:
        words = history_text.tag_accepted_that_was_there(tag, proposal.existing_tag, named)
    else:
        words = history_text.tag_changed_and_accepted(
            tag, suggested_tag, named, existing=proposal.existing_tag
        )
        # The suggested one was turned down in the same step.
        changed_values.append(library.tag_value(model.id, suggested_tag))

    _record(
        session,
        actor,
        "ai.proposal_accepted",
        proposal,
        words,
        model=model,
        changed_values=changed_values,
    )


def _record_added(session: Session, proposal: _Decided, model: LinkedItem, words: Words) -> None:
    """The last step of the group: the app put what the owner accepted on the model.

    The step of the owner holds the old and new value.
    """
    _record(session, APP, "ai.proposal_applied", proposal, words, model=model)


def tag_undone(
    session: Session,
    actor: Actor,
    proposal: _Decided,
    tag: str,
    *,
    before: Sequence[str],
    was_as_accepted: bool,
) -> None:
    """The undo of a tag that AI added by itself, or that the owner accepted.

    ``before`` are the tags that the model had until now. ``was_as_accepted``: he didn't change the
    tag after he accepted it, for example by keeping it as his own.
    """
    tag = _as_written(before, tag)
    model = _model(session, proposal)
    after = library.model_context(session, model.id).tags
    changes = {"tags": change(list(before), list(after))}
    accepted = _newest_entry(session, model.id, proposal.id, ("ai.proposal_accepted",))

    # Only what AI did by itself has an undo in the history, which this entry then uses up.
    if accepted is None or accepted.undo.availability is not UndoAvailability.POSSIBLE:
        if accepted is not None and was_as_accepted:
            tags_line = history_text.tags_line(before, after)
            words = history_text.tag_undone(model, tag, tags_line, accepted.occurred_at)
        else:
            # Accepted in the library itself, or changed since.
            words = history_text.tag_removed(model, tag, before=before, after=after)

        _record(
            session,
            actor,
            "ai.proposal_undone",
            proposal,
            words,
            model=model,
            changes=changes,
            changed_values=[library.tag_value(model.id, tag)],
        )

        return

    text = activity.undo_text(
        session,
        accepted.id,
        thing=history_text.the_tag(model, tag),
        change=history_text.tags_line(before, after),
    )
    words = Words(
        sentence=text.sentence, detail=text.detail, in_model=history_text.undid_the_tag(tag)
    )
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="ai.proposal_undone",
            target_type=model.kind,
            target_id=model.id,
            target_label=model.name,
            sentence=text.sentence,
            detail=text.detail,
            items=(history.with_own_words(actor.type, model, words), *_run_items(proposal)),
            changes=changes,
            facts={"proposal_id": str(proposal.id), "kind": proposal.kind},
            ai=_facts_about_run(proposal),
            dedupe_key=f"ai.proposal_undone:{proposal.id}",
            undoes_event_id=accepted.id,
        ),
    )


# --- Texts and rejections -----------------------------------------------------------------------


def text_accepted(session: Session, actor: Actor, proposal: _Decided, text: str) -> None:
    """A description, or the summary beside it."""
    before = proposal.based_on["text"]

    model = _model(session, proposal)
    value = (
        library.description_value(model.id)
        if proposal.kind == ProposalKind.DESCRIPTION
        else history.summary_value(model.id)
    )
    named = _named_model(session, proposal, model)
    _record(
        session,
        actor,
        "ai.proposal_accepted",
        proposal,
        history_text.description_accepted(edited=text != proposal.value["text"], model=named),
        model=model,
        changes={proposal.kind: change(before, text)},
        changed_values=[value],
    )

    # An accepted summary stays in this module: nothing is added to the model.
    if proposal.kind == ProposalKind.DESCRIPTION:
        _record_added(session, proposal, model, history_text.description_added(named))


def rejected(session: Session, actor: Actor, proposal: _Decided) -> None:
    """Nothing on the model changes, but the same suggestion won't come back."""
    model = _model(session, proposal)
    named = _named_model(session, proposal, model)

    if proposal.kind == ProposalKind.TAG:
        tag = proposal.value["tag"]
        words = history_text.tag_rejected(tag, named)
        changed_values = [library.tag_value(model.id, tag)]
    else:
        words = history_text.description_rejected(named)
        changed_values = []

    _record(
        session,
        actor,
        "ai.proposal_rejected",
        proposal,
        words,
        model=model,
        outcome=ActivityOutcome.REJECTED,
        changed_values=changed_values,
    )


# --- Tags that AI added by itself ---------------------------------------------------------------

_UNDONE = "ai.proposal_undone"
_PUT_BACK = "ai.proposal_put_back"
_SEVERAL_REMOVED = "ai.tags_removed"
_SEVERAL_PUT_BACK = "ai.tags_put_back"
ABOUT_ADDED_TAGS = (
    "ai.proposal_accepted",
    _UNDONE,
    _PUT_BACK,
    _SEVERAL_REMOVED,
    _SEVERAL_PUT_BACK,
)
# One model has at most a few of these entries per tag.
_ENTRIES_LOOKED_AT = 200


@dataclass(frozen=True)
class TagOnModel:
    """One tag that was taken off a model or put back, with the tags around it."""

    tag: AiTag
    label: str
    before: Sequence[str]
    after: Sequence[str]


def ids_in(entry: ActivityEntry) -> list[UUID]:
    """The suggestions that an entry is about."""
    found = entry.facts.get("suggestion_ids") or [entry.facts.get("proposal_id")]

    return [UUID(one) for one in found if one]


def _newest_entry(
    session: Session, model_id: UUID, suggestion_id: UUID, actions: Sequence[str]
) -> ActivityEntry | None:
    """None when the tag was accepted in the library itself, which wrote its own entry."""
    wanted = ActivityFilter(item_ids=(model_id,), actions=tuple(actions))
    entries, _ = activity.list_events(session, wanted, limit=_ENTRIES_LOOKED_AT)

    return next((entry for entry in entries if suggestion_id in ids_in(entry)), None)


def entry_of_undo(session: Session, proposal: _Decided) -> ActivityEntry | None:
    model_id = _model(session, proposal).id

    return _newest_entry(session, model_id, proposal.id, (_UNDONE,))


def added_tags_changed(
    session: Session, actor: Actor, changed: Sequence[TagOnModel], *, is_back: bool
) -> UUID | None:
    """The owner took off what AI added by itself, or put it back. One entry for one press.

    It undoes the entry before it when that is about exactly these tags. None: more than one entry.
    """
    entries = {
        entry.id: entry
        for one in changed
        if (entry := _newest_entry(session, one.tag.model_id, one.tag.id, ABOUT_ADDED_TAGS))
    }
    ids = {one.tag.id for one in changed}
    only = next(iter(entries.values())) if len(entries) == 1 else None

    if (
        only is not None
        and set(ids_in(only)) == ids
        and only.undo.availability is UndoAvailability.POSSIBLE
    ):
        return _turned_round(session, actor, changed, only, is_back=is_back)

    if len(changed) > 1 and not is_back:
        return _several_removed(session, actor, changed)

    recorded = [_one_changed(session, actor, one, is_back=is_back) for one in changed]

    return recorded[0] if len(recorded) == 1 else None


def _turned_round(
    session: Session,
    actor: Actor,
    changed: Sequence[TagOnModel],
    entry: ActivityEntry,
    *,
    is_back: bool,
) -> UUID:
    first = changed[0]
    is_one = len(changed) == 1
    text = activity.undo_text(
        session,
        entry.id,
        thing=history_text.the_tag(_model(session, first.tag), first.label) if is_one else None,
        change=history_text.tags_line(first.before, first.after) if is_one else None,
    )
    one_action = _PUT_BACK if is_back else _UNDONE
    several_action = _SEVERAL_PUT_BACK if is_back else _SEVERAL_REMOVED

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=one_action if is_one else several_action,
            target_type=entry.target_type,
            target_id=entry.target_id,
            target_label=entry.target_label,
            sentence=text.sentence,
            detail=text.detail,
            items=_items_of(session, actor, changed, is_back=is_back),
            changes={"tags": change(list(first.before), list(first.after))} if is_one else {},
            facts={"suggestion_ids": [str(one.tag.id) for one in changed]},
            ai=_facts_about_run(first.tag) if is_one else None,
            dedupe_key=f"{one_action}:{entry.id}",
            undoes_event_id=entry.id,
        ),
    )


def _items_of(
    session: Session, actor: Actor, changed: Sequence[TagOnModel], *, is_back: bool
) -> tuple[LinkedItem, ...]:
    """Every model once, with the sentence for its own history."""
    by_model: dict[UUID, list[TagOnModel]] = {}

    for one in changed:
        by_model.setdefault(one.tag.model_id, []).append(one)

    items = []

    for of_model in by_model.values():
        model = _model(session, of_model[0].tag)
        own = _own_words(of_model, is_back=is_back)
        items.append(history.with_own_words(actor.type, model, own))

    runs = {item.id: item for one in changed for item in _run_items(one.tag)}

    return (*items, *runs.values())


def _own_words(of_model: Sequence[TagOnModel], *, is_back: bool) -> Words:
    labels = ", ".join(f'"{one.label}"' for one in of_model)
    word = "tag" if len(of_model) == 1 else "tags"
    sentence = t"Put back the {word} {labels}" if is_back else t"Removed the {word} {labels}"
    detail = history_text.tags_line(of_model[0].before, of_model[-1].after)

    return Words(sentence=sentence, detail=detail)


def _several_removed(session: Session, actor: Actor, changed: Sequence[TagOnModel]) -> UUID:
    models = {one.tag.id: _model(session, one.tag) for one in changed}
    tags = [f'"{one.label}" of {models[one.tag.id].name}' for one in changed]
    values = [library.tag_value(one.tag.model_id, one.label) for one in changed]

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=_SEVERAL_REMOVED,
            target_type="model",
            target_id=None,
            sentence=t"Removed {len(changed)} tags added by AI",
            detail=f"{', '.join(tags)}.",
            items=_items_of(session, actor, changed, is_back=False),
            facts={"suggestion_ids": [str(one.tag.id) for one in changed]},
            undo=history.while_unchanged(values),
            ends_undo=history.changed(values),
        ),
    )


def _one_changed(session: Session, actor: Actor, one: TagOnModel, *, is_back: bool) -> UUID:
    """When the entry before it can't be undone any more, or was about more tags."""
    model = _model(session, one.tag)

    if is_back:
        words = Words(
            sentence=t"Put back {history_text.the_tag(model, one.label)}",
            detail=history_text.tags_line(one.before, one.after),
            in_model=t'Put back the tag "{one.label}"',
        )
    else:
        words = history_text.tag_removed(model, one.label, before=one.before, after=one.after)

    return _record(
        session,
        actor,
        _PUT_BACK if is_back else _UNDONE,
        one.tag,
        words,
        model=model,
        changes={"tags": change(list(one.before), list(one.after))},
        changed_values=[library.tag_value(model.id, one.label)],
    )


def allowed_again(session: Session, actor: Actor, row: Suggestion) -> UUID:
    """The owner took a rejection back. Of a rule too: the library has no words for it."""
    model = history.model_item(session, row.model_id)
    words = Words(
        sentence=t'Allowed the tag "{row.tag}" for {model} again',
        in_model=t'Allowed the tag "{row.tag}" again',
    )

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="ai.tag_allowed_again",
            target_type=model.kind,
            target_id=model.id,
            target_label=model.name,
            sentence=words.sentence,
            detail=words.detail,
            items=(history.with_own_words(actor.type, model, words),),
            facts={"suggestion_ids": [str(row.id)]},
        ),
    )
