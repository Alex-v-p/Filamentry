""" "Keep my own tags", and keeping one tag that AI added (D2, "Tags and description")."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import NotFoundError
from filamentry.library import history_page_text, history_text
from filamentry.library.contracts import TagState
from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.records import get_model, log, model_item
from filamentry.library.tag_history import find_tag, log_tag, snapshot
from filamentry.library.text import fold
from filamentry.library.undo_rows import MODEL_ROWS, TAG_ROWS, rows_of
from filamentry.library.undo_values import model_value


def set_own_tags_only(session: Session, actor: Actor, model_id: UUID, is_on: bool) -> UUID | None:
    """On: nothing suggests or adds a tag to this model any more. What it has stays."""
    model = get_model(session, model_id, lock=True)

    if model.own_tags_only == is_on:
        return None

    before = rows_of(session, [model.id], tables=MODEL_ROWS)
    model.own_tags_only = is_on
    session.flush()
    item = model_item(model)
    words = history_page_text.own_tags_only(item, is_on)

    return log(
        session,
        actor,
        "model.own_tags_only",
        item,
        words.sentence,
        words.detail,
        models=[item],
        before=before,
        changes={"own_tags_only": change(not is_on, is_on)},
        changed_values=[model_value(model.id, "own_tags_only")],
    )


def keep_tag(session: Session, actor: Actor, model_id: UUID, label: str) -> UUID | None:
    """A tag that came from a suggestion becomes one of the owner's own."""
    model = get_model(session, model_id, lock=True)
    tag = find_tag(session, model.id, fold(label))

    if tag is None or tag.state not in VISIBLE_TAG_STATES:
        raise NotFoundError("This model does not have that tag.")

    if tag.state != TagState.ACCEPTED:
        return None

    rows_before = rows_of(session, [model.id], tables=TAG_ROWS)
    before = snapshot(tag)
    tag.state = TagState.MANUAL
    tag.proposal_id = None
    tag.origin = None
    tag.applied_by = None
    tag.owner_changed_at = utc_now()
    session.flush()

    return log_tag(
        session,
        actor,
        "tag.kept",
        model,
        tag,
        history_text.tag_kept(model_item(model), tag.label, True),
        changes={"kept": change(False, True)},
        facts={tag.key: change(before, snapshot(tag))},
        before=rows_before,
    )
