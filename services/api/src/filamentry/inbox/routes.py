"""HTTP routes of the inbox. They only read; every save is at ``/alerts``."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from filamentry.alerts.contracts import AlertKind
from filamentry.core.database import SessionDep
from filamentry.core.pagination import Limit, Offset
from filamentry.inbox import service
from filamentry.inbox.schemas import InboxDetail, InboxPage, InboxWhen, Watched
from filamentry.inbox.watched import watched

router = APIRouter(prefix="/inbox", tags=["inbox"])


@router.get("")
def get_inbox(
    session: SessionDep,
    kind: Annotated[list[AlertKind] | None, Query()] = None,
    when: InboxWhen = InboxWhen.TODAY,
    first_day: Annotated[date | None, Query(alias="from")] = None,
    last_day: Annotated[date | None, Query(alias="to")] = None,
    to_look_at: bool = False,
    q: Annotated[str, Query(max_length=100)] = "",
    limit: Limit = 24,
    offset: Offset = 0,
) -> InboxPage:
    """``from`` and ``to`` are local days, both included, and win over ``when``."""
    return service.page(
        session,
        kinds=tuple(kind or ()),
        when=when,
        first_day=first_day,
        last_day=last_day,
        to_look_at=to_look_at,
        text=q,
        limit=limit,
        offset=offset,
    )


@router.get("/watched")
def get_watched(session: SessionDep) -> Watched:
    """The side column of the inbox."""
    return watched(session)


@router.get("/{alert_id}")
def get_inbox_alert(alert_id: UUID, session: SessionDep) -> InboxDetail:
    return service.detail(session, alert_id)
