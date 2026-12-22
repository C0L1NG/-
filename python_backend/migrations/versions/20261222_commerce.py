"""Operational evidence, TOTP replay prevention and channel instructions."""

from alembic import op

revision = "20261222_commerce"
down_revision = "20261219_finance_review"


def upgrade():
    op.execute("""CREATE TABLE admin_counters (
        user_id uuid PRIMARY KEY REFERENCES users(id), last_step bigint NOT NULL)""")
    op.execute("""CREATE TABLE operator_audit (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), actor_id uuid REFERENCES users(id),
        operation varchar(128) NOT NULL, target uuid, status int NOT NULL, code varchar(80),
        request_id varchar(32), created_at timestamptz(6) NOT NULL DEFAULT now())""")
    op.execute("CREATE INDEX operator_time_idx ON operator_audit(created_at DESC,id)")
    op.execute("""CREATE TABLE payout_reviews (
        withdrawal_id uuid PRIMARY KEY REFERENCES withdrawals(id), reviewer_id uuid NOT NULL REFERENCES users(id),
        version int NOT NULL, created_at timestamptz(6) NOT NULL DEFAULT now())""")
    op.execute("""CREATE TABLE transfer_jobs (
        withdrawal_id uuid PRIMARY KEY REFERENCES withdrawals(id), merchant varchar(32) NOT NULL,
        app_id varchar(32) NOT NULL, state varchar(32) NOT NULL DEFAULT 'queued',
        bill_no varchar(64) UNIQUE, package text, attempts int NOT NULL DEFAULT 0,
        next_check timestamptz(6) NOT NULL DEFAULT now(), updated_at timestamptz(6) NOT NULL DEFAULT now(),
        CONSTRAINT transfer_state CHECK (state IN ('queued','unknown','waiting','success','failed','blocked')))""")
    op.execute(
        "CREATE INDEX transfer_due ON transfer_jobs(next_check) WHERE state <> 'success' AND state <> 'failed'"
    )
    op.execute("""CREATE TABLE checkout_intents (
        order_id uuid PRIMARY KEY REFERENCES orders(id), payer_hash varchar(64) NOT NULL,
        created_at timestamptz(6) NOT NULL DEFAULT now(), next_check timestamptz(6) NOT NULL DEFAULT now(),
        channel_state varchar(32) NOT NULL DEFAULT 'PENDING', prepay_id varchar(128))""")
    op.execute("CREATE INDEX checkout_due ON checkout_intents(next_check)")
    op.execute("CREATE INDEX customer_order_rate ON orders(customer_id,created_at)")
    op.execute("CREATE INDEX agent_order_rate ON orders(promoter_id,created_at)")
    for table in ("operator_audit", "payout_reviews"):
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION prevent_financial_record_mutation()"
        )


def downgrade():
    raise RuntimeError("Preserve financial evidence")
