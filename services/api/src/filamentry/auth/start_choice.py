"""What the owner starts with: an empty library or the demo data (D9, F4 and F5).

Only at the first setup. A reset never offers it, and nothing on the page tells whether there is
data already.
"""

from enum import StrEnum

from sqlalchemy.orm import Session

from filamentry.demo import service as demo
from filamentry.demo.service import DemoStatus


class StartWith(StrEnum):
    EMPTY = "empty"
    DEMO = "demo"


def is_demo_offered(session: Session) -> bool:
    """Not when it is there already, because sign-in was turned off before."""
    return demo.read_progress(session).status is DemoStatus.NONE


def start(session: Session, choice: StartWith) -> bool:
    """In the transaction that saves the password, so closing the page doesn't stop the loading.
    Returns whether the demo data is coming."""
    if choice is not StartWith.DEMO or not is_demo_offered(session):
        return False

    demo.request_load(session, is_part_of_setup=True)

    return True
