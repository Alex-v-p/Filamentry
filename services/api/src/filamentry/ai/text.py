"""Text that PostgreSQL can store."""

from typing import Annotated

from pydantic import AfterValidator


def _refuse_unstorable(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Remove the invisible NUL character from this text.")

    # Half of a character pair, for example an emoji that was cut in two.
    if any("\ud800" <= character <= "\udfff" for character in value):
        raise ValueError("Remove the incomplete character from this text.")

    return value


def _refuse_invisible(value: str) -> str:
    if not value.isprintable():
        raise ValueError("Use one line without invisible characters.")

    return value


PlainText = Annotated[str, AfterValidator(_refuse_unstorable)]
# For short text that a model writes, such as a tag.
VisibleText = Annotated[str, AfterValidator(_refuse_invisible)]
