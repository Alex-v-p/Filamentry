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


def _uuid(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.Uuid(), nullable=nullable)


def _of(table: str, name: str, *, primary_key: bool = False) -> sa.Column[object]:
    """A row that goes with the row it belongs to."""
    return sa.Column(
        name,
        sa.Uuid(),
        sa.ForeignKey(f"{table}.id", ondelete="CASCADE"),
        primary_key=primary_key,
        nullable=False,
    )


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
        _flag("meaning_on"),
        _flag("sample_ai_on"),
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
        _instant("state_since", nullable=True),
        _json("test_steps", nullable=True),
        _instant("tested_at", nullable=True),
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
        _text("started_by", nullable=True),
        _instant("kept_until", nullable=True),
        _instant("created_at"),
    )
    op.create_index("ix_ai_runs_status", "ai_runs", ["status", "created_at"])
    op.create_index("ix_ai_runs_model_id", "ai_runs", ["model_id"])
    op.create_table(
        "ai_run_items",
        _id(),
        _of("ai_runs", "run_id"),
        _uuid("model_id"),
        _integer("position"),
        _text("state"),
        _text("reason", nullable=True),
        _instant("started_at", nullable=True),
        _instant("finished_at", nullable=True),
        sa.UniqueConstraint("run_id", "position", name="uq_ai_run_items_run_id_position"),
    )
    op.create_index("ix_ai_run_items_model_id", "ai_run_items", ["model_id"])
    op.create_table(
        "ai_waiting_turns",
        _id(),
        _text("queue"),
        _uuid("run_id", nullable=True),
        _instant("ends_at"),
        _instant("created_at"),
    )
    op.create_index("ix_ai_waiting_turns_queue", "ai_waiting_turns", ["queue", "created_at"])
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
        "ai_suggestions",
        _id(),
        _uuid("model_id"),
        _text("maker"),
        _text("state"),
        _text("tag"),
        _text("normalised"),
        _json("reason"),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("ai_runs.id")),
        _json("fingerprint"),
        _flag("sample"),
        _flag("is_automatic"),
        _flag("is_kept"),
        _text("changed_to", nullable=True),
        _text("existing_tag", nullable=True),
        _uuid("library_proposal_id", nullable=True),
        _instant("decided_at", nullable=True),
        _integer("version"),
        _instant("created_at"),
        _instant("updated_at"),
    )
    op.create_index("ix_ai_suggestions_model_id", "ai_suggestions", ["model_id"])
    op.create_index("ix_ai_suggestions_run_id", "ai_suggestions", ["run_id"])
    op.create_index("ix_ai_suggestions_state", "ai_suggestions", ["state"])
    op.create_index(
        "uq_ai_suggestions_open",
        "ai_suggestions",
        ["model_id", "normalised"],
        unique=True,
        postgresql_where=sa.text("state = 'open'"),
    )
    op.create_table(
        "ai_changes",
        _id(),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("ai_runs.id"), nullable=False),
        _text("sort"),
        _uuid("collection_id", nullable=True),
        _text("name", nullable=True),
        _json("items"),
        _text("state"),
        _flag("sample"),
        _text("save_key", nullable=True),
        _instant("ends_at"),
        _instant("decided_at", nullable=True),
        _json("outcome", nullable=True),
        _integer("version"),
        _instant("created_at"),
        _instant("updated_at"),
        sa.UniqueConstraint("run_id", name="uq_ai_changes_run_id"),
    )
    op.create_table(
        "ai_change_panels",
        _of("ai_changes", "change_id", primary_key=True),
        sa.Column("panel_id", sa.Uuid(), primary_key=True),
        _instant("opened_at"),
    )
    op.create_table(
        "ai_meaning_texts",
        _id(),
        _uuid("model_id"),
        _text("field"),
        sa.Column("text", sa.Text(), nullable=False),
        _text("text_sha256"),
        _text("embedding_model", nullable=True),
        sa.Column("vector", sa.LargeBinary()),
        _instant("compared_at", nullable=True),
        _instant("created_at"),
        sa.UniqueConstraint(
            "model_id",
            "field",
            "text_sha256",
            name="uq_ai_meaning_texts_model_id_field_text_sha256",
        ),
    )
    op.create_table(
        "ai_detection_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        _text("sensitivity"),
        _integer("persistence_s"),
        _integer("keep_recent_s"),
        _integer("version"),
        _instant("created_at"),
        _instant("updated_at"),
    )
    op.create_table(
        "ai_detection_switches",
        sa.Column("source", sa.String(), primary_key=True),
        _flag("is_on"),
        _instant("changed_at"),
        _uuid("trial_id", nullable=True),
        _text("trial_model", nullable=True),
        _integer("version"),
        _instant("created_at"),
        _instant("updated_at"),
    )
    op.create_table(
        "ai_detection_changes",
        _id(),
        _uuid("attempt_id"),
        _instant("at"),
        _text("stopped_by", nullable=True),
        _instant("created_at"),
        sa.UniqueConstraint("attempt_id", "at", name="uq_ai_detection_changes_attempt_id_at"),
    )
    op.create_table(
        "ai_saved_prints",
        _id(),
        _uuid("printer_id"),
        _uuid("attempt_id", nullable=True),
        _text("state"),
        sa.Column("max_bytes", sa.BigInteger(), nullable=False),
        sa.Column("last_day", sa.Date(), nullable=False),
        _instant("started_at", nullable=True),
        _instant("ended_at", nullable=True),
        _integer("version"),
        _instant("created_at"),
        _instant("updated_at"),
    )
    op.create_index(
        "uq_ai_saved_prints_open",
        "ai_saved_prints",
        ["printer_id"],
        unique=True,
        postgresql_where=sa.text("state IN ('waiting', 'saving')"),
    )
    op.create_table(
        "ai_saved_pictures",
        _id(),
        _of("ai_saved_prints", "saved_print_id"),
        _text("origin"),
        _instant("taken_at"),
        _text("media_type"),
        _integer("size_bytes"),
        _text("sha256"),
        _text("path"),
        _instant("created_at"),
        sa.UniqueConstraint(
            "saved_print_id", "sha256", name="uq_ai_saved_pictures_saved_print_id_sha256"
        ),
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
        _json("scores", nullable=True),
        _json("reached", nullable=True),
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
        _text("kind"),
        _flag("is_example"),
        _text("place", nullable=True),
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
    op.create_index(
        "uq_ai_trials_result",
        "ai_trials",
        ["place"],
        unique=True,
        postgresql_where=sa.text("place = 'result'"),
    )
    op.create_index(
        "uq_ai_trials_new",
        "ai_trials",
        ["kind"],
        unique=True,
        postgresql_where=sa.text("place = 'new'"),
    )
    op.create_table(
        "ai_trial_pictures",
        _id(),
        _of("ai_trials", "trial_id"),
        _integer("position"),
        _text("origin"),
        _text("label", nullable=True),
        _flag("skipped"),
        _flag("left_out"),
        _instant("taken_at", nullable=True),
        _text("file_name", nullable=True),
        _text("media_type"),
        _integer("size_bytes"),
        _text("sha256"),
        _text("pixel_sha256"),
        _text("path", nullable=True),
        _uuid("added_after_run_id", nullable=True),
        _uuid("upload_id", nullable=True),
        _instant("removed_at", nullable=True),
        _instant("created_at"),
        sa.UniqueConstraint("trial_id", "sha256", name="uq_ai_trial_pictures_trial_id_sha256"),
    )
    op.create_index("ix_ai_trial_pictures_position", "ai_trial_pictures", ["trial_id", "position"])
    op.create_table(
        "ai_trial_runs",
        _id(),
        _of("ai_trials", "trial_id"),
        _text("state"),
        _text("model_version", nullable=True),
        _flag("sample"),
        _integer("done"),
        _integer("total"),
        _text("stop_reason", nullable=True),
        _uuid("job_id", nullable=True),
        _instant("started_at", nullable=True),
        _instant("finished_at", nullable=True),
        _instant("created_at"),
    )
    op.create_index("ix_ai_trial_runs_trial_id", "ai_trial_runs", ["trial_id"])
    op.create_index(
        "uq_ai_trial_runs_running",
        "ai_trial_runs",
        ["trial_id"],
        unique=True,
        postgresql_where=sa.text("state = 'running'"),
    )
    op.create_table(
        "ai_trial_scores",
        _of("ai_trial_runs", "run_id", primary_key=True),
        _of("ai_trial_pictures", "picture_id", primary_key=True),
        _json("scores", nullable=True),
        _text("reason", nullable=True),
    )
    op.create_index("ix_ai_trial_scores_picture_id", "ai_trial_scores", ["picture_id"])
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
        "ai_trial_scores",
        "ai_trial_runs",
        "ai_trial_pictures",
        "ai_trials",
        "ai_detection_reports",
        "ai_detection_watches",
        "ai_detection_samples",
        "ai_saved_pictures",
        "ai_saved_prints",
        "ai_detection_changes",
        "ai_detection_switches",
        "ai_detection_settings",
        "ai_meaning_texts",
        "ai_change_panels",
        "ai_changes",
        "ai_suggestions",
        "ai_proposals",
        "ai_waiting_turns",
        "ai_run_items",
        "ai_runs",
        "ai_health",
        "ai_controls",
    ):
        op.drop_table(table)
