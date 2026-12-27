"""Tables for suggested tags and other proposals about one model."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, IdMixin, TimestampMixin, VersionMixin


class Proposal(IdMixin, VersionMixin, TimestampMixin, Base):
    __tablename__ = "ai_proposals"
    __table_args__ = (
        # A rerun never stacks a second copy of a suggestion that still waits.
        Index(
            "uq_ai_proposals_pending",
            "model_id",
            "kind",
            "normalised",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )

    run_id: Mapped[UUID] = mapped_column(ForeignKey("ai_runs.id"), index=True)
    kind: Mapped[str]
    model_id: Mapped[UUID | None] = mapped_column(index=True)
    model_name: Mapped[str | None]
    value: Mapped[dict[str, Any]]
    normalised: Mapped[str] = mapped_column(Text)
    based_on: Mapped[dict[str, Any]]
    evidence: Mapped[dict[str, Any]]
    provider_kind: Mapped[str]
    model_version: Mapped[str | None]
    sample: Mapped[bool]
    status: Mapped[str]
    automatic: Mapped[bool]
    accepted_value: Mapped[dict[str, Any] | None]
    # Accepted while the model had this tag already, as it is written there: nothing was added.
    existing_tag: Mapped[str | None]
    # The id the library knows this tag suggestion by; an edited tag gets a new one.
    library_proposal_id: Mapped[UUID | None]
    correlation_id: Mapped[str]
    decided_at: Mapped[datetime | None]


class Suggestion(IdMixin, VersionMixin, TimestampMixin, Base):
    """A suggested tag for one model, by a rule or by AI."""

    __tablename__ = "ai_suggestions"
    __table_args__ = (
        # One open suggestion per model and tag, whoever made it.
        Index(
            "uq_ai_suggestions_open",
            "model_id",
            "normalised",
            unique=True,
            postgresql_where=text("state = 'open'"),
        ),
    )

    model_id: Mapped[UUID] = mapped_column(index=True)
    maker: Mapped[str]  # contracts.SuggestionMaker
    state: Mapped[str] = mapped_column(index=True)  # contracts.SuggestionState
    tag: Mapped[str]
    normalised: Mapped[str]  # "25 mm" and "25mm" are the same tag
    # A code with its named places, never a text that a model wrote as it came. Under "notes" what
    # the decisions need to be taken back (``tag_closing.notes_of``).
    reason: Mapped[dict[str, Any]]
    # None for a rule.
    run_id: Mapped[UUID | None] = mapped_column(ForeignKey("ai_runs.id"), index=True)
    # Per thing it was based on (name, notes, tags, ...) a hash, to say what changed since.
    fingerprint: Mapped[dict[str, Any]]
    sample: Mapped[bool]
    # Added by itself, and whether the owner pressed "Keep as mine" since.
    is_automatic: Mapped[bool]
    is_kept: Mapped[bool]
    # The owner's own word when he changed it.
    changed_to: Mapped[str | None]
    # Accepted while the model had this tag already, as it is written there: nothing was added.
    existing_tag: Mapped[str | None]
    # The id the library knows this suggestion by.
    library_proposal_id: Mapped[UUID | None]
    decided_at: Mapped[datetime | None]
