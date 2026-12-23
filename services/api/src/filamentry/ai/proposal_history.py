"""The history entries about suggestions: one per run that suggested, one per decision.

The library writes nothing about tags and descriptions that came from AI, so these entries also
carry its values: what the owner changes there later ends the undo here, and the other way round.
"""

from collections.abc import Sequence
from typing import Any

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    APP,
    NO_UNDO,
    ActivityEvent,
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
from filamentry.ai.models import Proposal, Run
from filamentry.library import service as library

_FEATURE = {
    ProposalKind.TAG: Feature.TAGS,
    ProposalKind.SUMMARY: Feature.SUMMARIES,
    ProposalKind.DESCRIPTION: Feature.SUMMARIES,
}


def _facts_about_run(proposal: Proposal) -> dict[str, Any]:
    return {
        "capability": proposal.kind,
        "model": proposal.model_version,
        "sample": proposal.sample,
        "automatic": proposal.automatic,
        "proposal_id": str(proposal.id),
        "run_id": str(proposal.run_id),
        "references": proposal.evidence,
    }


def _run_item(proposal: Proposal) -> LinkedItem:
    return history.run_item(proposal.run_id, _FEATURE[ProposalKind(proposal.kind)])


def _model(session: Session, proposal: Proposal) -> LinkedItem:
    assert proposal.model_id is not None  # noqa: S101 - only proposed filters have no model

    return history.model_item(session, proposal.model_id, proposal.model_name)


def _named_model(session: Session, correlation_id: str, model: LinkedItem) -> LinkedItem | None:
    """The model when a step has to name it: the title of its group only has a number then."""
    return model if history.is_for_several_models(session, correlation_id) else None


def _record(
    session: Session,
    actor: Actor,
    action: str,
    proposal: Proposal,
    words: Words,
    *,
    model: LinkedItem,
    changes: dict[str, Any] | None = None,
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
    changed_values: Sequence[str] = (),
    can_undo: bool = False,
) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type=model.kind,
            target_id=model.id,
            target_label=model.name,
            sentence=words.sentence,
            detail=words.detail,
            items=(history.with_own_words(actor.type, model, words), _run_item(proposal)),
            changes=changes or {},
            facts={"proposal_id": str(proposal.id), "kind": proposal.kind},
            outcome=outcome,
            ai=_facts_about_run(proposal),
            undo=history.while_unchanged(changed_values) if can_undo else NO_UNDO,
            ends_undo=history.changed(changed_values),
            dedupe_key=f"{action}:{proposal.id}",
        ),
    )


# --- Suggested ----------------------------------------------------------------------------------


def suggested(session: Session, run: Run, waiting: Sequence[Proposal]) -> None:
    """Everything one run left for the owner to decide, as one entry."""
    if not waiting:
        return

    tags = [one.value["tag"] for one in waiting if one.kind == ProposalKind.TAG]
    fields = [field for one in waiting for field in one.evidence.get("fields", ())]
    model = _model(session, waiting[0])
    named = _named_model(session, run.correlation_id, model)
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
            dedupe_key=f"ai.proposal_proposed:{run.id}",
        ),
    )


# --- Tags ---------------------------------------------------------------------------------------


def _as_written(tags: Sequence[str], tag: str) -> str:
    """As the library writes this tag, for example without double spaces."""
    return next((one for one in tags if library.is_same_tag(one, tag)), tag)


def tag_accepted(session: Session, actor: Actor, proposal: Proposal, tag: str) -> None:
    """Call it when the tag is on the model."""
    model = _model(session, proposal)
    after = library.model_context(session, model.id).tags
    label = _as_written(after, tag)
    before = [one for one in after if one != label]
    suggested_tag = proposal.value["tag"]
    changed_values = [library.tag_value(model.id, label)]
    named = _named_model(session, proposal.correlation_id, model)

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
    session: Session, actor: Actor, proposal: Proposal, tag: str, *, is_edited: bool
) -> None:
    """Accepted, while the model had the tag already: nothing was added, so nothing to undo.

    ``is_edited``: the owner made another tag of the suggested one, which is turned down.
    """
    assert proposal.existing_tag is not None  # noqa: S101 - the caller found it on the model
    model = _model(session, proposal)
    named = _named_model(session, proposal.correlation_id, model)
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


def _record_added(session: Session, proposal: Proposal, model: LinkedItem, words: Words) -> None:
    """The last step of the group: the app put what the owner accepted on the model.

    The step of the owner holds the old and new value.
    """
    _record(session, APP, "ai.proposal_applied", proposal, words, model=model)


def tag_undone(
    session: Session,
    actor: Actor,
    proposal: Proposal,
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
    accepted = history.entry_of_acceptance(
        session,
        model_id=model.id,
        correlation_id=proposal.correlation_id,
        proposal_id=proposal.id,
    )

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
            items=(history.with_own_words(actor.type, model, words), _run_item(proposal)),
            changes=changes,
            facts={"proposal_id": str(proposal.id), "kind": proposal.kind},
            ai=_facts_about_run(proposal),
            dedupe_key=f"ai.proposal_undone:{proposal.id}",
            undoes_event_id=accepted.id,
        ),
    )


# --- Texts and rejections -----------------------------------------------------------------------


def text_accepted(session: Session, actor: Actor, proposal: Proposal, text: str) -> None:
    """A description, or the summary beside it."""
    before = proposal.based_on["text"]

    model = _model(session, proposal)
    value = (
        library.description_value(model.id)
        if proposal.kind == ProposalKind.DESCRIPTION
        else history.summary_value(model.id)
    )
    named = _named_model(session, proposal.correlation_id, model)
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


def rejected(session: Session, actor: Actor, proposal: Proposal) -> None:
    """Nothing on the model changes, but the same suggestion won't come back."""
    model = _model(session, proposal)
    named = _named_model(session, proposal.correlation_id, model)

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
