"""Identifiers. UUIDv7 sorts by creation time, which keeps indexes and default ordering cheap."""

from uuid import UUID, uuid7


def new_id() -> UUID:
    return uuid7()
