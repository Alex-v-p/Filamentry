"""What the owner searched for lately, and the offer to remember words that found nothing."""

from datetime import timedelta
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.ids import new_id
from filamentry.library.contracts import NameOffer
from filamentry.library.contracts import RecentSearch as RecentSearchInfo
from filamentry.library.models import Alias, DeclinedName, Model, RecentSearch
from filamentry.library.records import get_model
from filamentry.library.text import clean_label, fold

KEPT = 8

# The second search belongs to the first one when it came this soon (D1, "Remember my words").
_SAME_HUNT = timedelta(minutes=10)
_LONGEST_NAME = 60


def recent_searches(session: Session) -> list[RecentSearchInfo]:
    """The last 8 different searches, newest first."""
    rows = session.scalars(
        select(RecentSearch)
        .order_by(RecentSearch.searched_at.desc(), RecentSearch.id.desc())
        .limit(KEPT)
    )

    return [RecentSearchInfo(row.id, row.text) for row in rows]


def record_search(session: Session, text: str) -> None:
    """The same words again move to the front, written as they were typed last."""
    text = clean_label(text, "A search")
    values = {
        "text": text,
        "searched_at": utc_now(),
        "opened_model_id": None,
        "opened_at": None,
    }
    session.execute(
        insert(RecentSearch)
        .values(id=new_id(), key=fold(text), **values)
        .on_conflict_do_update(index_elements=[RecentSearch.key], set_=values)
    )
    kept = (
        select(RecentSearch.id)
        .order_by(RecentSearch.searched_at.desc(), RecentSearch.id.desc())
        .limit(KEPT)
    )
    session.execute(delete(RecentSearch).where(RecentSearch.id.not_in(kept)))


def clear_recent_searches(session: Session) -> None:
    session.execute(delete(RecentSearch))


# --- "Find it faster next time?" ----------------------------------------------------------------


def remember_opened(session: Session, text: str, model_id: UUID) -> None:
    """This search led to opening the model."""
    row = session.scalar(select(RecentSearch).where(RecentSearch.key == fold(text)))

    if row is not None:
        row.opened_model_id = model_id
        row.opened_at = utc_now()


def name_offer(session: Session, model_id: UUID) -> NameOffer | None:
    """The words of the search before the one that led to this model, when nothing came of them.

    ASSUMPTION(name-offer-time): D1 offers it once and doesn't say how long it stays. Here it goes
    10 minutes after the model was opened.
    """
    model = get_model(session, model_id)
    led_here = session.scalar(
        select(RecentSearch)
        .where(
            RecentSearch.opened_model_id == model.id,
            RecentSearch.opened_at > utc_now() - _SAME_HUNT,
        )
        .order_by(RecentSearch.opened_at.desc())
        .limit(1)
    )

    if led_here is None:
        return None

    earlier = session.scalar(
        select(RecentSearch)
        .where(
            RecentSearch.searched_at < led_here.searched_at,
            RecentSearch.searched_at >= led_here.searched_at - _SAME_HUNT,
        )
        .order_by(RecentSearch.searched_at.desc())
        .limit(1)
    )

    if (
        earlier is None
        or earlier.opened_at is not None
        or not _is_new_name(session, model, earlier)
    ):
        return None

    return NameOffer(model.id, earlier.text)


def _is_new_name(session: Session, model: Model, search: RecentSearch) -> bool:
    other_names = session.scalars(select(Alias.key).where(Alias.model_id == model.id))
    known = {fold(model.name), *other_names}
    declined = session.get(DeclinedName, (model.id, search.key))

    return search.key not in known and declined is None and len(search.text) <= _LONGEST_NAME


def decline_name(session: Session, model_id: UUID, text: str) -> None:
    """The owner doesn't want these words for this model; they aren't offered again."""
    get_model(session, model_id)
    session.execute(
        insert(DeclinedName)
        .values(model_id=model_id, key=fold(text), created_at=utc_now())
        .on_conflict_do_nothing()
    )
