"""Disallow inferred bank verification and preserve review evidence."""

from alembic import op

revision = "20261215_ledger_guards"
down_revision = "20261212_finance_scope"


def upgrade():
    # No historical bank record captured scope at the time of verification.
    # Never infer it from use, even a previously successful withdrawal.
    op.execute("""
        UPDATE payout_accounts a SET status='retired'
        WHERE status IN ('active','pending') AND (
            provider='bank' OR NOT EXISTS (
                SELECT 1 FROM users u WHERE u.id=a.user_id AND u.wechat_open_id=a.account_reference
                  AND a.account_scope=CASE WHEN u.role='admin' THEN 'platform' ELSE 'agent' END
            )
        )
    """)
    op.execute("""
        UPDATE payment_inbox i SET last_error='REFUND_ORDER_CONFLICT'
        FROM refunds r WHERE i.status='failed' AND i.payload->>'type'='refunded'
          AND i.last_error='IntegrityError'
          AND r.payment_reference=i.provider||':'||(i.payload->>'transactionId')
          AND r.order_id::text<>i.payload->>'orderId'
    """)
    op.execute("""
        CREATE TABLE legacy_withdrawals (
          withdrawal_id uuid PRIMARY KEY REFERENCES withdrawals(id) ON DELETE RESTRICT,
          original_status varchar(20) NOT NULL
        )
    """)
    op.execute("""
        INSERT INTO legacy_withdrawals SELECT id,status FROM withdrawals w
        WHERE version=0 AND status IN ('processing','paid','rejected')
        AND NOT EXISTS(SELECT FROM withdrawal_actions a WHERE a.withdrawal_id=w.id)
        UNION
        SELECT withdrawal_id,'processing' FROM withdrawal_actions WHERE version=1 AND from_status='processing'
    """)
    op.execute("""
        CREATE FUNCTION protect_withdrawal_amount() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF OLD.amount IS DISTINCT FROM NEW.amount THEN
            RAISE EXCEPTION 'Withdrawal amount is immutable';
          END IF;
          RETURN NEW;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER protect_withdrawal_amount BEFORE UPDATE OF amount ON withdrawals
        FOR EACH ROW EXECUTE FUNCTION protect_withdrawal_amount()
    """)
    op.execute("""
        CREATE TABLE withdrawal_evidence (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          withdrawal_id uuid NOT NULL REFERENCES withdrawals(id) ON DELETE RESTRICT,
          actor_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
          channel_reference varchar(128) NOT NULL,
          reason varchar(256) NOT NULL,
          snapshot jsonb NOT NULL,
          created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
          UNIQUE(withdrawal_id,channel_reference)
        )
    """)
    op.execute("""
        CREATE TABLE refund_resolutions (
          inbox_id uuid PRIMARY KEY REFERENCES payment_inbox(id) ON DELETE RESTRICT,
          actor_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
          owning_order_id uuid NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
          channel_reference varchar(128) NOT NULL,
          reason varchar(256) NOT NULL,
          created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    for table in ("legacy_withdrawals", "withdrawal_evidence", "refund_resolutions"):
        op.execute(f"""CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table}
                       FOR EACH ROW EXECUTE FUNCTION prevent_financial_record_mutation()""")


def downgrade():
    raise RuntimeError("Restore a verified backup. Do not drop financial evidence.")
