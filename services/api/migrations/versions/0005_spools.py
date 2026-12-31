"""spools (owner: B5)

Reserved for its module during the first build, so parallel work keeps one Alembic head. The owning
slice fills it in. Once released it is frozen like any other revision.

Revision ID: 0005_spools
Revises: 0004_imports
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005_spools"
down_revision = "0004_imports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Lets an exclusion constraint compare plain values together with a time range.
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.create_table(
        "spools_attempts",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("planned_run_id", sa.Uuid(), nullable=True),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("settlement_number", sa.Integer(), nullable=False),
        sa.Column("is_voided", sa.Boolean(), nullable=False),
        sa.Column("label", sa.String(), nullable=True),
        sa.Column("printer_id", sa.Uuid(), nullable=True),
        sa.Column("reported_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reported_ended_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reported_ended_by", sa.DateTime(timezone=True), nullable=True),
        sa.Column("running_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", sa.String(), nullable=True),
        sa.Column(
            "uses", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column("is_removed", sa.Boolean(), nullable=False),
        sa.Column("same_print_open", sa.Boolean(), nullable=False),
        sa.Column("merged_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("later_part_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("attempt_id", name=op.f("pk_spools_attempts")),
        sa.UniqueConstraint("planned_run_id", name=op.f("uq_spools_attempts_planned_run_id")),
    )
    op.create_table(
        "spools_code_counters",
        sa.Column("letter", sa.String(), nullable=False),
        sa.Column("last_number", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("letter", name=op.f("pk_spools_code_counters")),
    )
    op.create_table(
        "spools_settings",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("low_stock_g", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("weight_old_after_days", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_spools_settings_single_row")),
        sa.CheckConstraint(
            "weight_old_after_days BETWEEN 1 AND 365",
            name=op.f("ck_spools_settings_old_after_a_year_at_most"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spools_settings")),
    )
    op.create_table(
        "spools_spools",
        sa.Column("code", sa.String(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("material", sa.String(), nullable=False),
        sa.Column("colour_name", sa.String(), nullable=True),
        sa.Column("colour_hex", sa.String(), nullable=True),
        sa.Column("brand", sa.String(), nullable=True),
        sa.Column("finish", sa.String(), nullable=True),
        sa.Column("family", sa.String(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("price", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("bought_net_g", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stock_revision", sa.Integer(), nullable=False),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("lot", sa.String(), nullable=True),
        sa.Column("label_printed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("bought_net_g > 0", name=op.f("ck_spools_spools_bought_net_positive")),
        sa.CheckConstraint("price >= 0", name=op.f("ck_spools_spools_price_not_negative")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spools_spools")),
        sa.UniqueConstraint("code", name=op.f("uq_spools_spools_code")),
    )
    op.create_index(
        "uq_spools_spools_label_in_use",
        "spools_spools",
        [sa.literal_column("lower(label)")],
        unique=True,
        postgresql_where=sa.text("retired_at IS NULL"),
    )
    op.create_table(
        "spools_reservations",
        sa.Column("planned_run_id", sa.Uuid(), nullable=False),
        sa.Column("spool_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.Integer(), nullable=True),
        sa.Column("reserved_g", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("estimate_g", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("estimate_provenance", sa.String(), nullable=False),
        sa.Column("waste_missing", sa.Boolean(), nullable=False),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_by", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by_attempt_id", sa.Uuid(), nullable=True),
        sa.Column("given_up_by_attempt_id", sa.Uuid(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "reserved_g > 0 AND estimate_g >= 0", name=op.f("ck_spools_reservations_amounts_valid")
        ),
        sa.ForeignKeyConstraint(
            ["spool_id"], ["spools_spools.id"], name=op.f("fk_spools_reservations_spool_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spools_reservations")),
    )
    op.create_index(
        op.f("ix_spools_reservations_planned_run_id"),
        "spools_reservations",
        ["planned_run_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_spools_reservations_spool_id"), "spools_reservations", ["spool_id"], unique=False
    )
    op.create_index(
        "uq_spools_reservations_active",
        "spools_reservations",
        ["planned_run_id", "spool_id", "channel"],
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text("state IN ('held', 'awaiting_settlement')"),
    )
    op.create_table(
        "spools_settlements",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("void_reason", sa.String(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("forms_shown", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("opened_lines", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["spools_attempts.attempt_id"],
            name=op.f("fk_spools_settlements_attempt_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spools_settlements")),
        sa.UniqueConstraint(
            "attempt_id", "number", name=op.f("uq_spools_settlements_attempt_id_number")
        ),
    )
    op.create_table(
        "spools_repeated_confirmations",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("settlement_number", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["spools_attempts.attempt_id"],
            name=op.f("fk_spools_repeated_confirmations_attempt_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spools_repeated_confirmations")),
    )
    op.create_index(
        op.f("ix_spools_repeated_confirmations_attempt_id"),
        "spools_repeated_confirmations",
        ["attempt_id"],
        unique=False,
    )
    op.create_table(
        "spools_slot_colour_answers",
        sa.Column("printer_id", sa.Uuid(), nullable=False),
        sa.Column("place", sa.String(), nullable=False),
        sa.Column("spool_id", sa.Uuid(), nullable=False),
        sa.Column("reported_colour", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["spool_id"], ["spools_spools.id"], name=op.f("fk_spools_slot_colour_answers_spool_id")
        ),
        sa.PrimaryKeyConstraint("printer_id", "place", name=op.f("pk_spools_slot_colour_answers")),
    )
    op.create_table(
        "spools_slot_intervals",
        sa.Column("printer_id", sa.Uuid(), nullable=False),
        sa.Column("slot_kind", sa.String(), nullable=False),
        sa.Column("channel", sa.Integer(), nullable=True),
        sa.Column("spool_id", sa.Uuid(), nullable=True),
        sa.Column("loaded_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("loaded_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("start_given", sa.String(), nullable=True),
        sa.Column("came_back_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        postgresql.ExcludeConstraint(
            (sa.column("printer_id"), "="),
            (sa.column("slot_kind"), "="),
            (sa.text("coalesce(channel, 0)"), "="),
            (sa.text("tstzrange(loaded_from, loaded_until)"), "&&"),
            where=sa.text("voided_at IS NULL AND slot_kind <> 'unknown'"),
            using="gist",
            name="ex_spools_slot_intervals_one_content",
        ),
        postgresql.ExcludeConstraint(
            (sa.column("spool_id"), "="),
            (sa.text("tstzrange(loaded_from, loaded_until)"), "&&"),
            where=sa.text("voided_at IS NULL AND spool_id IS NOT NULL"),
            using="gist",
            name="ex_spools_slot_intervals_one_place",
        ),
        sa.CheckConstraint(
            "(slot_kind = 'feeder') = (channel IS NOT NULL)",
            name=op.f("ck_spools_slot_intervals_only_feeders_have_channels"),
        ),
        sa.CheckConstraint(
            "slot_kind <> 'unknown' OR spool_id IS NOT NULL",
            name=op.f("ck_spools_slot_intervals_unknown_slot_holds_a_spool"),
        ),
        sa.CheckConstraint(
            "loaded_until > loaded_from", name=op.f("ck_spools_slot_intervals_ends_after_start")
        ),
        sa.ForeignKeyConstraint(
            ["spool_id"], ["spools_spools.id"], name=op.f("fk_spools_slot_intervals_spool_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spools_slot_intervals")),
    )
    op.create_table(
        "spools_tares",
        sa.Column("spool_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("tare_g", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("is_guess", sa.Boolean(), nullable=False),
        sa.Column("copied_from_label", sa.String(), nullable=True),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("tare_g >= 0", name=op.f("ck_spools_tares_not_negative")),
        sa.ForeignKeyConstraint(
            ["spool_id"], ["spools_spools.id"], name=op.f("fk_spools_tares_spool_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spools_tares")),
        sa.UniqueConstraint("spool_id", "number", name=op.f("uq_spools_tares_spool_id_number")),
    )
    op.create_table(
        "spools_settlement_lines",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("settlement_id", sa.Uuid(), nullable=False),
        sa.Column("superseded_by_id", sa.Uuid(), nullable=True),
        sa.Column("spool_id", sa.Uuid(), nullable=True),
        sa.Column("channel", sa.Integer(), nullable=True),
        sa.Column("grams", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("provenance", sa.String(), nullable=False),
        sa.Column("after_weigh_in_g", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("part_after_unknown", sa.Boolean(), nullable=False),
        sa.Column("began_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("split_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("waste_missing", sa.Boolean(), nullable=False),
        sa.Column("estimate_g", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("estimate_was_current", sa.Boolean(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "grams >= 0", name=op.f("ck_spools_settlement_lines_grams_not_negative")
        ),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["spools_attempts.attempt_id"],
            name=op.f("fk_spools_settlement_lines_attempt_id"),
        ),
        sa.ForeignKeyConstraint(
            ["settlement_id"],
            ["spools_settlements.id"],
            name=op.f("fk_spools_settlement_lines_settlement_id"),
        ),
        sa.ForeignKeyConstraint(
            ["spool_id"], ["spools_spools.id"], name=op.f("fk_spools_settlement_lines_spool_id")
        ),
        sa.ForeignKeyConstraint(
            ["superseded_by_id"],
            ["spools_settlements.id"],
            name=op.f("fk_spools_settlement_lines_superseded_by_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spools_settlement_lines")),
    )
    op.create_index(
        op.f("ix_spools_settlement_lines_settlement_id"),
        "spools_settlement_lines",
        ["settlement_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_spools_settlement_lines_spool_id"),
        "spools_settlement_lines",
        ["spool_id"],
        unique=False,
    )
    op.create_index(
        "uq_spools_settlement_lines_active",
        "spools_settlement_lines",
        ["attempt_id", "spool_id", "channel"],
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text("superseded_by_id IS NULL"),
    )
    op.create_table(
        "spools_weigh_ins",
        sa.Column("spool_id", sa.Uuid(), nullable=False),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("place_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("gross_g", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("tare_id", sa.Uuid(), nullable=True),
        sa.Column("stated_net_g", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("corrects_amount", sa.Boolean(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("during_attempt_id", sa.Uuid(), nullable=True),
        sa.Column("relation", sa.String(), nullable=True),
        sa.Column("not_counted", sa.String(), nullable=True),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(gross_g IS NOT NULL AND stated_net_g IS NULL) OR (gross_g IS NULL AND tare_id IS NULL AND stated_net_g >= 0)",
            name=op.f("ck_spools_weigh_ins_weighed_or_stated"),
        ),
        sa.CheckConstraint(
            "relation IS NULL OR during_attempt_id IS NOT NULL",
            name=op.f("ck_spools_weigh_ins_relation_names_the_print"),
        ),
        sa.ForeignKeyConstraint(
            ["spool_id"], ["spools_spools.id"], name=op.f("fk_spools_weigh_ins_spool_id")
        ),
        sa.ForeignKeyConstraint(
            ["tare_id"], ["spools_tares.id"], name=op.f("fk_spools_weigh_ins_tare_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spools_weigh_ins")),
    )
    op.create_index(
        "ix_spools_weigh_ins_latest", "spools_weigh_ins", ["spool_id", "place_at"], unique=False
    )
    op.create_table(
        "spools_ledger_entries",
        sa.Column("spool_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("grams", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("began_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("provenance", sa.String(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("settlement_line_id", sa.Uuid(), nullable=True),
        sa.Column("reverses_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["reverses_id"],
            ["spools_ledger_entries.id"],
            name=op.f("fk_spools_ledger_entries_reverses_id"),
        ),
        sa.ForeignKeyConstraint(
            ["settlement_line_id"],
            ["spools_settlement_lines.id"],
            name=op.f("fk_spools_ledger_entries_settlement_line_id"),
        ),
        sa.ForeignKeyConstraint(
            ["spool_id"], ["spools_spools.id"], name=op.f("fk_spools_ledger_entries_spool_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spools_ledger_entries")),
        sa.UniqueConstraint("reverses_id", name=op.f("uq_spools_ledger_entries_reverses_id")),
    )
    op.create_index(
        "ix_spools_ledger_entries_effect",
        "spools_ledger_entries",
        ["spool_id", "occurred_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_spools_ledger_entries_settlement_line_id"),
        "spools_ledger_entries",
        ["settlement_line_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("spools_ledger_entries")
    op.drop_table("spools_weigh_ins")
    op.drop_table("spools_settlement_lines")
    op.drop_table("spools_tares")
    op.drop_table("spools_slot_intervals")
    op.drop_table("spools_slot_colour_answers")
    op.drop_table("spools_repeated_confirmations")
    op.drop_table("spools_settlements")
    op.drop_table("spools_reservations")
    op.drop_table("spools_spools")
    op.drop_table("spools_settings")
    op.drop_table("spools_code_counters")
    op.drop_table("spools_attempts")
