"""Record new payout account decisions without inventing dates for legacy records."""

from alembic import op

revision = "20261202_payout_decision_time"
down_revision = "20261029_hardening"


def upgrade():
    op.execute("ALTER TABLE payout_accounts ADD COLUMN decided_at TIMESTAMPTZ(6)")


def downgrade():
    raise RuntimeError("Do not discard financial evidence; deploy a forward repair")
