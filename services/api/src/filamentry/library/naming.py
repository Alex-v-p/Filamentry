"""The owner's list of tags: one spelling per tag, and it stays when no model has it any more."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.ids import new_id
from filamentry.library.models import TagName
from filamentry.library.text import clean_label, fold


def keep_tag_name(session: Session, label: str) -> TagName:
    """The tag as it is written in the list, added when it is new: the first spelling is kept.

    It stays locked, so that the tag isn't renamed or deleted while a model gets it.
    """
    label = clean_label(label, "A tag")
    now = utc_now()
    session.execute(
        insert(TagName)
        .values(
            id=new_id(), key=fold(label), label=label, version=1, created_at=now, updated_at=now
        )
        .on_conflict_do_nothing(index_elements=[TagName.key])
    )

    return session.scalars(
        select(TagName)
        .where(TagName.key == fold(label))
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    ).one()
