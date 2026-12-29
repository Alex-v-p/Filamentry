"""Tables of the watched folders. Registered through ``imports/models.py``.

The files of a folder are ``WatchedFile`` and its shares ``WatchedSubfolder``, by ``folder_id``.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin
from filamentry.core.errors import ChangedElsewhereError


class _OwnerVersionMixin:
    """Counts only what the owner changed. A check writes on these rows all the time, and that must
    not refuse what he is typing meanwhile."""

    version: Mapped[int] = mapped_column(default=1)

    def take_change(self, version_read: int) -> None:
        if version_read != self.version:
            raise ChangedElsewhereError(self.version)

        self.version += 1


class Folder(IdMixin, TimestampMixin, _OwnerVersionMixin, Base):
    """One watched folder, by its place below the location. Never an absolute path."""

    __tablename__ = "imports_folders"

    path: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str]
    interval: Mapped[str]  # a ``schemas.CheckInterval``
    collection: Mapped[str | None]  # where its models go; None: no collection
    is_paused: Mapped[bool] = mapped_column(default=False)
    automatic: Mapped[bool] = mapped_column(default=False)
    # Folders inside this one that are watched apart ("Keep both").
    skips: Mapped[list[str]]
    is_demo: Mapped[bool] = mapped_column(default=False)

    state: Mapped[str]
    state_since: Mapped[datetime | None]
    root_identity: Mapped[str | None]
    other_identity: Mapped[str | None]
    disk_question_id: Mapped[UUID | None]
    is_empty_confirmed: Mapped[bool] = mapped_column(default=False)
    loss_recorded: Mapped[bool] = mapped_column(default=False)
    lost_since: Mapped[datetime | None]
    lost_reason: Mapped[str | None]
    reason_since: Mapped[datetime | None]
    alerted_reason: Mapped[str | None]
    skipped_links: Mapped[list[str]]
    other_files: Mapped[int] = mapped_column(default=0)  # of a kind that isn't accepted

    next_check_at: Mapped[datetime | None] = mapped_column(index=True)
    last_check_at: Mapped[datetime | None]
    last_good_check_at: Mapped[datetime | None]
    # A check that is under way. Null: none is, or the number isn't known yet.
    check_started_at: Mapped[datetime | None]
    files_checked: Mapped[int | None]
    files_to_check: Mapped[int | None]
    is_check_ending: Mapped[bool] = mapped_column(default=False)  # the owner ends this check


class FirstLook(IdMixin, TimestampMixin, _OwnerVersionMixin, Base):
    """What the first look at a folder found, and the choices of the owner so far."""

    __tablename__ = "imports_first_looks"

    folder_id: Mapped[UUID] = mapped_column(ForeignKey("imports_folders.id"), unique=True)
    state: Mapped[str]  # a ``schemas.FirstLookState``
    files_read: Mapped[int] = mapped_column(default=0)
    files_total: Mapped[int | None]  # None: still counting
    groups: Mapped[dict[str, Any]]  # what was read: ``facts.LookFacts``
    choices: Mapped[dict[str, Any]]  # ``facts.LookChoices``, and how far "Add" is
    finished_at: Mapped[datetime | None]


class LeftOutFile(IdMixin, CreatedMixin, Base):
    """A file that isn't offered again while its content stays the same.

    ``sha256`` None: it is over the size limit, so it wasn't read. Then its place, size and time of
    change stand for the content.
    """

    __tablename__ = "imports_left_out"
    __table_args__ = (
        Index(
            "uq_imports_left_out_content",
            "folder_id",
            "sha256",
            unique=True,
            postgresql_where=text("sha256 IS NOT NULL"),
        ),
        Index(
            "uq_imports_left_out_place",
            "folder_id",
            "path",
            unique=True,
            postgresql_where=text("sha256 IS NULL"),
        ),
    )

    folder_id: Mapped[UUID] = mapped_column(ForeignKey("imports_folders.id"), index=True)
    sha256: Mapped[str | None]
    path: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    mtime_ns: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str]  # a ``schemas.LeftOutReason``
    is_gone: Mapped[bool] = mapped_column(default=False)
