"""ai: controls, health, runs, proposals, detection and trials (owner: B10)

Revision ID: 0009_ai
Revises: 0008_alerts
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009_ai"
down_revision = "0008_alerts"
branch_labels = None
depends_on = None


def _id() -> sa.Column[object]:
    return sa.Column("id", sa.Uuid(), primary_key=True)


def _instant(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _text(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.String(), nullable=nullable)


def _json(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, postgresql.JSONB(), nullable=nullable)


def _integer(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.Integer(), nullable=False)


def _flag(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.Boolean(), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "ai_controls",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        _flag("enabled"),
        _flag("ask_enabled"),
        _flag("tags_enabled"),
        _flag("summaries_enabled"),
        _flag("detection_enabled"),
        _flag("auto_generate"),
        _flag("auto_accept_tags"),
        _integer("queue_limit"),
        _integer("run_timeout_s"),
        _integer("background_expiry_s"),
        _text("detection_sensitivity"),
        _integer("detection_persistence_s"),
        _integer("version"),
        _instant("created_at"),
        _instant("updated_at"),
    )
    op.create_table(
        "ai_health",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        _text("state"),
        _text("detail", nullable=True),
        _json("capabilities", nullable=True),
        _instant("checked_at"),
    )
    op.create_table(
        "ai_runs",
        _id(),
        _text("feature"),
        _text("status"),
        _text("provider_kind"),
        _text("model_name", nullable=True),
        _flag("sample"),
        sa.Column("model_id", sa.Uuid()),
        _json("request"),
        _json("inputs"),
        _json("result", nullable=True),
        _text("error_code", nullable=True),
        _text("error", nullable=True),
        sa.Column("job_id", sa.Uuid()),
        _text("correlation_id"),
        sa.Column("retry_of", sa.Uuid()),
        _instant("expires_at", nullable=True),
        _instant("started_at", nullable=True),
        _instant("finished_at", nullable=True),
        _instant("created_at"),
    )
    op.create_index("ix_ai_runs_status", "ai_runs", ["status", "created_at"])
    op.create_index("ix_ai_runs_model_id", "ai_runs", ["model_id"])
    op.create_table(
        "ai_proposals",
        _id(),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("ai_runs.id"), nullable=False),
        _text("kind"),
        sa.Column("model_id", sa.Uuid()),
        _text("model_name", nullable=True),
        _json("value"),
        sa.Column("normalised", sa.Text(), nullable=False),
        _json("based_on"),
        _json("evidence"),
        _text("provider_kind"),
        _text("model_version", nullable=True),
        _flag("sample"),
        _text("status"),
        _flag("automatic"),
        _json("accepted_value", nullable=True),
        _text("existing_tag", nullable=True),
        sa.Column("library_proposal_id", sa.Uuid()),
        _text("correlation_id"),
        _instant("decided_at", nullable=True),
        _integer("version"),
        _instant("created_at"),
        _instant("updated_at"),
    )
    op.create_index("ix_ai_proposals_run_id", "ai_proposals", ["run_id"])
    op.create_index("ix_ai_proposals_model_id", "ai_proposals", ["model_id"])
    op.create_index(
        "uq_ai_proposals_pending",
        "ai_proposals",
        ["model_id", "kind", "normalised"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_table(
        "ai_detection_samples",
        _id(),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("printer_id", sa.Uuid(), nullable=False),
        _integer("slot"),
        _integer("looks"),
        _instant("sampled_at"),
        _text("status"),
        _text("reason", nullable=True),
        _text("frame_key", nullable=True),
        _instant("frame_at", nullable=True),
        _text("evidence_path", nullable=True),
        _json("findings"),
        _text("model_version", nullable=True),
        _flag("sample_output"),
        _flag("simulated"),
        _instant("created_at"),
        sa.UniqueConstraint("attempt_id", "slot", name="uq_ai_detection_samples_attempt_id_slot"),
    )
    op.create_index("ix_ai_detection_samples_printer_id", "ai_detection_samples", ["printer_id"])
    op.create_table(
        "ai_detection_watches",
        _id(),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        _instant("attempt_started_at", nullable=True),
        _instant("seen_running_at"),
        _instant("ended_at", nullable=True),
        _instant("created_at"),
        sa.UniqueConstraint("attempt_id", name="uq_ai_detection_watches_attempt_id"),
    )
    op.create_table(
        "ai_detection_reports",
        _id(),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        _text("kind"),
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        _json("sample_ids"),
        _instant("created_at"),
        sa.UniqueConstraint("attempt_id", "kind", name="uq_ai_detection_reports_attempt_id_kind"),
    )
    op.create_table(
        "ai_trials",
        _id(),
        _text("name"),
        _text("status"),
        sa.Column("job_id", sa.Uuid()),
        _integer("interval_s"),
        _text("sensitivity"),
        _integer("persistence_s"),
        _text("provider_kind", nullable=True),
        _text("model_version", nullable=True),
        _json("result", nullable=True),
        _instant("created_at"),
    )
    op.create_table(
        "ai_trial_frames",
        _id(),
        sa.Column(
            "trial_id",
            sa.Uuid(),
            sa.ForeignKey("ai_trials.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _integer("offset_s"),
        _text("expected", nullable=True),
        _text("media_type"),
        _text("path"),
        _flag("checked", nullable=True),
        _json("findings", nullable=True),
        _instant("created_at"),
        sa.UniqueConstraint("trial_id", "offset_s", name="uq_ai_trial_frames_trial_id_offset_s"),
    )


def downgrade() -> None:
    for table in (
        "ai_trial_frames",
        "ai_trials",
        "ai_detection_reports",
        "ai_detection_watches",
        "ai_detection_samples",
        "ai_proposals",
        "ai_runs",
        "ai_health",
        "ai_controls",
    ):
        op.drop_table(table)
