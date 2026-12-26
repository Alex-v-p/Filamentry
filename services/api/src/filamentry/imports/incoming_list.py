"""All imports: one row per import, a turned-down file included, with counts per status."""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports.contracts_adding import StatusFilter
from filamentry.imports.schemas_adding import ImportListOut, ImportRowOut


class SourceFilter(StrEnum):
    COMPUTER = "computer"
    PHONE = "phone"
    FOLDER = "folder"  # any watched folder; ``folder_id`` names one


class Within(StrEnum):
    TODAY = "today"
    WEEK = "7d"
    MONTH = "30d"


class ImportSort(StrEnum):
    NEWEST = "newest"
    OLDEST = "oldest"
    NAME = "name"


@dataclass(frozen=True)
class ListFilters:
    source: SourceFilter | None = None
    folder_id: UUID | None = None
    within: Within | None = None
    text: str | None = None
    ids: tuple[UUID, ...] = ()


def list_imports(
    session: Session,
    filters: ListFilters,
    *,
    status: StatusFilter | None,
    sort: ImportSort,
    limit: int,
    offset: int,
) -> ImportListOut:
    raise NotImplementedError


def row_of(session: Session, import_id: UUID) -> ImportRowOut:
    raise NotImplementedError
