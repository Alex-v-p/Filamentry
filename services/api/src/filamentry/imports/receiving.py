"""Taking in one file: looked at, refused or stored, and queued to be read."""

from dataclasses import dataclass
from typing import BinaryIO
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.orm import Session

from filamentry.imports.contracts_adding import Device


class HandedIn(BaseModel):
    """What a repeated upload with the same key gets back: the import, or the turned-down row."""

    id: UUID


@dataclass(frozen=True)
class LookedAt:
    name: str
    sha256: str


def look_at(stream: BinaryIO, name: str | None) -> LookedAt:
    raise NotImplementedError


def receive(
    session: Session, stream: BinaryIO, found: LookedAt, drop_id: UUID, device: Device | None
) -> HandedIn:
    raise NotImplementedError


def replace_file(session: Session, import_id: UUID, stream: BinaryIO, found: LookedAt) -> None:
    raise NotImplementedError


def add_sliced_file(session: Session, import_id: UUID, stream: BinaryIO, found: LookedAt) -> None:
    raise NotImplementedError


def read_again(session: Session, import_id: UUID) -> None:
    raise NotImplementedError
