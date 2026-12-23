"""The printer status in the header: facts only, the web app makes the words."""

from sqlalchemy.orm import Session

from filamentry.printer.schemas import HeaderStatus


def current(session: Session) -> HeaderStatus | None:
    raise NotImplementedError
