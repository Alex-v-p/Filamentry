"""The one-time setup code in the server log, from the moment the API starts."""

import logging

from sqlalchemy.exc import SQLAlchemyError

from filamentry.auth import service
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings

logger = logging.getLogger(__name__)

SETUP_CODE_MESSAGE = "One-time setup code to choose the password: %s"


def log_setup_code_at_start() -> None:
    """Prints a code only when this start creates it: a restart prints nothing."""
    if not get_settings().auth_enabled:
        return

    try:
        with unit_of_work() as session:
            new_code = service.ensure_setup_code(session)
    except SQLAlchemyError:
        # The API still has to start; reading the session makes the code then.
        logger.warning(
            "The database didn't answer at start. The setup code, if one is needed, is printed "
            "when the setup page is opened. If none appears, run python -m filamentry.auth.reset "
            "in the API container: it prints a new one."
        )
        return

    # Logged after the commit, so the printed code is one that works.
    if new_code:
        logger.warning(SETUP_CODE_MESSAGE, new_code)
