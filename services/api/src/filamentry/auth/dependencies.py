"""The session check used by every protected route."""

from typing import Annotated

from fastapi import Depends

from filamentry.activity.contracts import OWNER, Actor
from filamentry.core.errors import NotSignedInError
from filamentry.core.settings import get_settings


def require_owner() -> Actor:
    """Returns the owner, or refuses the request.

    Until the sign-in slice replaces this body, it fails closed whenever sign-in is enabled.
    """
    if get_settings().auth_enabled:
        raise NotSignedInError("Sign in to continue.")

    return OWNER


OwnerDep = Annotated[Actor, Depends(require_owner)]
