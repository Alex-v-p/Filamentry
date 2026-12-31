"""Allow unnamed material and multiple pending allocations. No amounts are rewritten."""

from alembic import op

revision = "0014_quick_ledger"
down_revision = "0013_trial_uploads"
branch_labels = None
depends_on = None

_INDEX = "uq_spools_settlement_lines_active"


def _active_index(condition: str) -> None:
    op.drop_index(_INDEX, table_name="spools_settlement_lines")
    op.execute(
        f"CREATE UNIQUE INDEX {_INDEX} ON spools_settlement_lines "
        f"(attempt_id, spool_id, channel) NULLS NOT DISTINCT WHERE {condition}"
    )


def upgrade() -> None:
    # Freeze the interpretation of pre-upgrade evidence without rewriting any amount.
    op.execute("""UPDATE spools_settlements SET opened_lines = opened_lines || '[{"before_quick": true}]'::jsonb
                WHERE NOT opened_lines @> '[{"before_quick": true}]'::jsonb""")
    op.alter_column("spools_spools", "material", nullable=True)
    _active_index("superseded_by_id IS NULL AND spool_id IS NOT NULL")


def downgrade() -> None:
    op.execute("""UPDATE spools_settlements SET opened_lines = opened_lines - (jsonb_array_length(opened_lines)-1)
                WHERE opened_lines -> -1 = '{"before_quick": true}'::jsonb""")
    # Let PostgreSQL refuse a lossy downgrade if the owner has used either new feature.
    op.alter_column("spools_spools", "material", nullable=False)
    _active_index("superseded_by_id IS NULL")
