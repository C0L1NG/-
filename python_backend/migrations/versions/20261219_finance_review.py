"""Bound posting direction and log every successful release of a payment destination."""

import sqlalchemy as sa
from alembic import op

revision = "20261219_finance_review"
down_revision = "20261216_review_controls"

BOUNDS = """(kind <> 'refund' OR (debt_delta >= 0 AND debt_delta <= amount AND balance_delta <= 0))
AND (kind NOT IN ('commission','withdrawal_release') OR
     (debt_delta >= -amount AND debt_delta <= 0 AND balance_delta >= 0))"""


def upgrade():
    if (
        op.get_bind()
        .execute(sa.text(f"SELECT 1 FROM wallet_movements WHERE NOT ({BOUNDS}) LIMIT 1"))
        .scalar()
    ):
        raise RuntimeError("Invalid historical wallet movement. Reconcile before upgrade.")
    op.create_check_constraint("wallet_movements_direction_check", "wallet_movements", BOUNDS)
    op.execute("""CREATE TABLE payout_destination_access (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        withdrawal_id uuid NOT NULL REFERENCES withdrawals(id) ON DELETE RESTRICT,
        actor_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        version integer NOT NULL,
        created_at timestamptz(6) NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    op.execute("""CREATE TRIGGER payout_access_append_only BEFORE UPDATE OR DELETE ON payout_destination_access
                  FOR EACH ROW EXECUTE FUNCTION prevent_financial_record_mutation()""")


def downgrade():
    raise RuntimeError("Forward-only audit migration")
