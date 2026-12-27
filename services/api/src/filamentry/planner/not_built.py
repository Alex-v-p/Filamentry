"""The answer of a planner route whose part isn't built yet."""

from typing import NoReturn

from filamentry.core.errors import DomainError


class NotBuiltYetError(DomainError):
    """A 5xx, so the key of the request stays open and a page never reads it as a refusal."""

    status = 501
    code = "not_built_yet"
    title = "This isn't available yet"


def not_built() -> NoReturn:
    """Never made-up data: each slice of the planner replaces its own calls of this."""
    raise NotBuiltYetError("This part of the planner isn't built yet.")
