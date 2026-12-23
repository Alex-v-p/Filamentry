"""Replays are harmless: the same key returns the first result and changes nothing."""

import hashlib
import json
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import Header
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from filamentry.core.database import Base, CreatedMixin
from filamentry.core.errors import ConflictError

# Consequential requests require this header; the client reuses the key when it retries.
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=200)]


class IdempotencyRecord(CreatedMixin, Base):
    __tablename__ = "idempotency_records"

    scope: Mapped[str] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(primary_key=True)
    fingerprint: Mapped[str]
    result: Mapped[dict[str, Any] | None]


def fingerprint(value: BaseModel | dict[str, Any]) -> str:
    data = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)

    return hashlib.sha256(canonical.encode()).hexdigest()


def run_once[T: BaseModel](
    session: Session,
    *,
    scope: str,
    key: str,
    request: BaseModel | dict[str, Any],
    result_type: type[T],
    operation: Callable[[], T],
) -> T:
    """Runs ``operation`` once per ``(scope, key)`` inside the caller's transaction.

    A concurrent duplicate waits on the primary key until the first transaction ends. A key reused
    for a different request is a client bug and is refused. ``scope`` includes the target ID when
    the URL names one, for example ``spools.weigh:<spool id>``.
    """
    request_fingerprint = fingerprint(request)
    claimed = session.execute(
        insert(IdempotencyRecord)
        .values(scope=scope, key=key, fingerprint=request_fingerprint)
        .on_conflict_do_nothing()
        .returning(IdempotencyRecord.key)
    ).scalar_one_or_none()

    if claimed is None:
        stored = session.execute(
            select(IdempotencyRecord).where(
                IdempotencyRecord.scope == scope, IdempotencyRecord.key == key
            )
        ).scalar_one()

        if stored.fingerprint != request_fingerprint:
            raise ConflictError(
                "This request key was already used for a different change.",
                code="idempotency_key_reused",
            )

        return result_type.model_validate(stored.result)

    result = operation()
    record = session.get_one(IdempotencyRecord, (scope, key))
    record.result = result.model_dump(mode="json")

    return result
