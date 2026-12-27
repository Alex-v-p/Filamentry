"""What the app does by itself when something changed, and every minute."""

from sqlalchemy.orm import Session, sessionmaker


def follow_plan(factory: sessionmaker[Session]) -> None:
    """Nothing yet. PL6 fills it in: the plan after a failure or a new slice, a plan that is
    finished, reminders and alerts. It runs without a lock of its own, and may run at any time."""
