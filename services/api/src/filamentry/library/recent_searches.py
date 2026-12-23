"""What the owner searched for lately."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.library.contracts import NameOffer, RecentSearch


def recent_searches(session: Session) -> list[RecentSearch]:
    raise NotImplementedError


def record_search(session: Session, text: str) -> None:
    raise NotImplementedError


def clear_recent_searches(session: Session) -> None:
    raise NotImplementedError


def name_offer(session: Session, model_id: UUID) -> NameOffer | None:
    raise NotImplementedError


def decline_name(session: Session, model_id: UUID, text: str) -> None:
    raise NotImplementedError
