"""alerts (owner: B9)

Reserved for its module during the first build, so parallel work keeps one Alembic head. The owning
slice fills it in. Once released it is frozen like any other revision.

Revision ID: 0008_alerts
Revises: 0007_printer
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008_alerts"
down_revision = "0007_printer"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "alerts_incidents",
        sa.Column("incident_key", sa.String(), nullable=False),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("severity", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("about", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("printer_id", sa.Uuid(), nullable=True),
        sa.Column("attempt_id", sa.Uuid(), nullable=True),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("first_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", sa.String(), nullable=True),
        sa.Column("new_since", sa.DateTime(timezone=True), nullable=False),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("answer", sa.String(), nullable=True),
        sa.Column("handled_by_answer", sa.Boolean(), nullable=False),
        sa.Column("result_noted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("spool_id", sa.Uuid(), nullable=True),
        sa.Column("subject_id", sa.Uuid(), nullable=True),
        sa.Column("code", sa.String(), nullable=True),
        sa.Column("not_watched_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_scripted", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alerts_incidents")),
    )
    op.create_index(
        op.f("ix_alerts_incidents_attempt_id"), "alerts_incidents", ["attempt_id"], unique=False
    )
    op.create_index(
        op.f("ix_alerts_incidents_handled_at"), "alerts_incidents", ["handled_at"], unique=False
    )
    op.create_index(
        op.f("ix_alerts_incidents_incident_key"), "alerts_incidents", ["incident_key"], unique=False
    )
    op.create_index(
        op.f("ix_alerts_incidents_spool_id"), "alerts_incidents", ["spool_id"], unique=False
    )
    op.create_index(
        op.f("ix_alerts_incidents_started_at"), "alerts_incidents", ["started_at"], unique=False
    )
    op.create_index(
        "uq_alerts_incidents_open_key",
        "alerts_incidents",
        ["incident_key"],
        unique=True,
        postgresql_where=sa.text("resolved_at IS NULL"),
    )
    op.create_table(
        "alerts_findings",
        sa.Column("finding_key", sa.String(), nullable=False),
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["incident_id"], ["alerts_incidents.id"], name=op.f("fk_alerts_findings_incident_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alerts_findings")),
        sa.UniqueConstraint("finding_key", name=op.f("uq_alerts_findings_finding_key")),
    )
    op.create_index(
        op.f("ix_alerts_findings_incident_id"), "alerts_findings", ["incident_id"], unique=False
    )

    op.create_table(
        "alerts_periods",
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unwatched", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["incident_id"], ["alerts_incidents.id"], name=op.f("fk_alerts_periods_incident_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alerts_periods")),
    )
    op.create_index(
        op.f("ix_alerts_periods_incident_id"), "alerts_periods", ["incident_id"], unique=False
    )
    op.create_table(
        "alerts_pictures",
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=True),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("taken_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("media_type", sa.String(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("gone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gone_why", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["incident_id"], ["alerts_incidents.id"], name=op.f("fk_alerts_pictures_incident_id")
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"], ["alerts_findings.id"], name=op.f("fk_alerts_pictures_finding_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alerts_pictures")),
        sa.UniqueConstraint(
            "incident_id", "sha256", name=op.f("uq_alerts_pictures_incident_id_sha256")
        ),
    )
    op.create_table(
        "alerts_settings",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("keep_pictures_s", sa.Integer(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alerts_settings")),
    )
    op.create_table(
        "alerts_kind_choices",
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("muted", sa.Boolean(), nullable=False),
        sa.Column("muted_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("until_attempt_id", sa.Uuid(), nullable=True),
        sa.Column("until_on_recording", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("kind", name=op.f("pk_alerts_kind_choices")),
    )
    op.create_table(
        "alerts_noted_results",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("noted_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("attempt_id", name=op.f("pk_alerts_noted_results")),
    )
    op.create_table(
        "alerts_printer_looks",
        sa.Column("printer_id", sa.Uuid(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("looked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_look_after_s", sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint("printer_id", name=op.f("pk_alerts_printer_looks")),
    )
    op.create_table(
        "alerts_finish_references",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("finish_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("attempt_id", name=op.f("pk_alerts_finish_references")),
    )


def downgrade() -> None:
    op.drop_table("alerts_finish_references")
    op.drop_table("alerts_printer_looks")
    op.drop_table("alerts_noted_results")
    op.drop_table("alerts_kind_choices")
    op.drop_table("alerts_settings")
    op.drop_table("alerts_pictures")
    op.drop_table("alerts_periods")
    op.drop_table("alerts_findings")
    op.drop_table("alerts_incidents")
