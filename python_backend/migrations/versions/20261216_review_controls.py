"""Identify legacy payout holds and bind channel exceptions to their inbox events."""

from alembic import op

revision = "20261216_review_controls"
down_revision = "20261215_ledger_guards"


def upgrade():
    op.execute("""
        CREATE TABLE withdrawal_destination_holds (
            withdrawal_id uuid PRIMARY KEY REFERENCES withdrawals(id) ON DELETE RESTRICT,
            reason varchar(64) NOT NULL
        )
    """)
    # Prior releases did not record why an account was retired. Quarantine
    # in-flight legacy destinations once, never relink or rewrite an old payout.
    op.execute("""
        INSERT INTO withdrawal_destination_holds
        SELECT w.id,'LEGACY_DESTINATION_REVIEW' FROM withdrawals w
        JOIN payout_accounts a ON w.account_id=a.id
        WHERE w.status IN ('pending','processing') AND
          (a.status='retired' OR NOT a.verified OR a.account_scope<>w.account_scope)
    """)
    op.execute("""CREATE TRIGGER destination_holds_append_only BEFORE UPDATE OR DELETE
        ON withdrawal_destination_holds FOR EACH ROW EXECUTE FUNCTION prevent_financial_record_mutation()""")
    op.execute("""
        CREATE TABLE payout_controls (
            user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE RESTRICT,
            paused boolean NOT NULL, updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute("""ALTER TABLE reconciliation_cases ADD COLUMN inbox_id uuid UNIQUE
        REFERENCES payment_inbox(id) ON DELETE RESTRICT""")
    op.execute("""
        UPDATE payment_inbox i SET last_error='PAYMENT_ORDER_CONFLICT'
        FROM orders o WHERE i.status='failed' AND i.payload->>'type'='paid'
          AND i.last_error='IntegrityError'
          AND o.payment_reference=i.provider||':'||(i.payload->>'transactionId')
          AND o.id::text<>i.payload->>'orderId'
    """)
    # Preserve existing case IDs, claim history and pending assignments.
    op.execute("""
        WITH collisions AS (
          SELECT i.id, 'Order ' || (i.payload->>'orderId') || ': ' ||
            CASE WHEN i.payload->>'type'='paid' THEN 'payment' ELSE 'refund' END ||
            ' conflict on event ' || i.id::text AS detail
          FROM payment_inbox i WHERE i.status='failed' AND i.last_error IN
            ('REFUND_ORDER_CONFLICT','PAYMENT_ORDER_CONFLICT')
        )
        INSERT INTO reconciliation_cases(id,inbox_id,detail,status,first_seen_at,last_seen_at)
        SELECT encode(sha256(convert_to(detail,'UTF8')),'hex'),id,detail,'open',now(),now()
        FROM collisions ON CONFLICT(id) DO UPDATE SET inbox_id=excluded.inbox_id,
          status=CASE WHEN reconciliation_cases.status='resolved' THEN 'open' ELSE reconciliation_cases.status END,
          acknowledged_by=CASE WHEN reconciliation_cases.status='resolved' THEN NULL ELSE reconciliation_cases.acknowledged_by END,
          resolved_at=NULL
    """)
    op.execute("""
        UPDATE reconciliation_cases c SET inbox_id=i.id,status='resolved',resolved_at=r.created_at
        FROM payment_inbox i JOIN refund_resolutions r ON r.inbox_id=i.id
        WHERE c.detail='Order '||(i.payload->>'orderId')||': refund conflict on event '||i.id::text
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup to preserve channel evidence and payment holds.")
