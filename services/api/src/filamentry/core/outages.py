"""Telling a database that cannot be reached from a mistake in a query."""

import psycopg
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as NoFreeConnectionError

# https://www.postgresql.org/docs/current/errcodes-appendix.html
CONNECTION_FAILURES = "08"
SERVER_STATES = {
    "53300",  # too many connections
    "57P01",  # shutting down
    "57P02",  # crashed
    "57P03",  # starting up
}


class CommitUnansweredError(SQLAlchemyError):
    """The database dropped out during a commit: nobody knows whether the change is stored."""


def is_database_outage(error: BaseException) -> bool:
    if isinstance(error, NoFreeConnectionError):
        return True

    if not isinstance(error, DBAPIError):
        return False

    if error.connection_invalidated:
        return True

    state = getattr(error.orig, "sqlstate", None)

    # Without a connection there is no server to give a code.
    if state is None:
        return isinstance(error.orig, psycopg.OperationalError)

    return state.startswith(CONNECTION_FAILURES) or state in SERVER_STATES
