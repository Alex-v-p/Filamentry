"""What the history says about the demo data as a whole. Neither entry has an undo (D9)."""

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEvent
from filamentry.activity.sentences import counted


def record_loaded(session: Session, models: int, spools: int) -> None:
    _record(session, "demo.loaded", "Loaded the demo data", models, spools)


def record_removed(session: Session, models: int, spools: int) -> None:
    _record(session, "demo.removed", "Removed the demo data", models, spools)


def _record(session: Session, action: str, sentence: str, models: int, spools: int) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=OWNER,
            action=action,
            target_type="demo",
            target_id=None,
            sentence=sentence,
            detail=f"{counted(models, 'model')} and {counted(spools, 'spool')}.",
            facts={"models": models, "spools": spools},
        ),
    )
