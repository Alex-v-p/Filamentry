"""One list shape for every collection endpoint."""

from typing import Annotated

from fastapi import Query
from pydantic import BaseModel

Limit = Annotated[int, Query(ge=1, le=200)]
# The upper bound is what PostgreSQL can count to; beyond it the query would fail.
Offset = Annotated[int, Query(ge=0, le=2**63 - 1)]


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int
