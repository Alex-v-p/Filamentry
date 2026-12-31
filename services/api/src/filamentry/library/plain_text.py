"""The text type of every request of the library."""

from typing import Annotated

from pydantic import AfterValidator, Field, StringConstraints


def _refuse_nul(value: str) -> str:
    """PostgreSQL cannot store or compare the NUL character."""
    if "\x00" in value:
        raise ValueError("Remove the invisible NUL character from this text.")

    return value


Text = Annotated[str, AfterValidator(_refuse_nul)]
Name = Annotated[Text, Field(min_length=1, max_length=300)]
ShortText = Annotated[Text, Field(max_length=300)]
LongText = Annotated[Text, Field(max_length=20_000)]

# Names as the owner types them in the library: spaces at both ends don't count (D1).
TagLabel = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=40),
    AfterValidator(_refuse_nul),
]
ListName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=60),
    AfterValidator(_refuse_nul),
]

# Of a new revision (D2, "Limits and validation").
RevisionLabel = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=120),
    AfterValidator(_refuse_nul),
]
WhatChanged = Annotated[Text, Field(max_length=500)]
