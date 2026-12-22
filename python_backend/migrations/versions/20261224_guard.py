"""Keep channel instructions and operator evidence separate from mutable queue state."""

from alembic import op

revision = "20261224_guard"
down_revision = "20261223_tenant"


def upgrade():
    op.execute("ALTER TABLE users ADD COLUMN approval_version integer NOT NULL DEFAULT 0")
    op.execute("""CREATE FUNCTION revoke_approvals() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      NEW.approval_version := OLD.approval_version + 1;
      RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER revoke_approvals BEFORE UPDATE OF role, is_active ON users
        FOR EACH ROW WHEN (NEW.role IS DISTINCT FROM OLD.role OR NEW.is_active IS DISTINCT FROM OLD.is_active)
        EXECUTE FUNCTION revoke_approvals()""")
    op.execute("""CREATE TABLE payout_gate (
        singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
        epoch uuid NOT NULL DEFAULT gen_random_uuid(), fingerprint text,
        revision text, snapshot text, prepared_at timestamptz, heartbeat timestamptz, first_version int, second_version int,
        first_admin uuid REFERENCES users(id), second_admin uuid REFERENCES users(id),
        CHECK(first_admin IS DISTINCT FROM second_admin OR first_admin IS NULL))""")
    op.execute("INSERT INTO payout_gate DEFAULT VALUES")
    op.execute(
        "ALTER TABLE transfer_jobs ADD COLUMN block_reason varchar(48), ADD COLUMN replacement uuid REFERENCES users(id), ADD COLUMN replacement_version integer"
    )
    op.execute("""CREATE TABLE payout_instructions (
        withdrawal_id uuid REFERENCES withdrawals(id), version integer NOT NULL,
        reviewer uuid REFERENCES users(id), claimant uuid NOT NULL REFERENCES users(id),
        reviewer_version integer, claimant_version integer,
        amount numeric(18,2) NOT NULL, account_id uuid NOT NULL REFERENCES payout_accounts(id),
        merchant varchar(32), app_id varchar(32), epoch uuid, fingerprint text,
        created_at timestamptz(6) NOT NULL DEFAULT now(),
        PRIMARY KEY(withdrawal_id, version),
        CHECK((merchant IS NULL) = (app_id IS NULL)))""")
    op.execute("""INSERT INTO payout_instructions
        (withdrawal_id,version,reviewer,claimant,amount,account_id,merchant,app_id)
        SELECT w.id,r.version+1,r.reviewer_id,w.claimed_by,w.amount,w.account_id,j.merchant,j.app_id
        FROM transfer_jobs j JOIN withdrawals w ON w.id=j.withdrawal_id
        JOIN payout_reviews r ON r.withdrawal_id=j.withdrawal_id""")
    op.execute("""UPDATE transfer_jobs SET state='blocked',block_reason='REAPPROVAL_REQUIRED'
        WHERE state IN ('queued','blocked')""")
    op.execute("""CREATE TABLE channel_times (
        reference text NOT NULL, refund boolean NOT NULL, order_id uuid NOT NULL REFERENCES orders(id),
        occurred_at timestamptz(6) NOT NULL, PRIMARY KEY(reference,refund))""")
    op.execute("""CREATE TABLE bill_reports (
        id uuid PRIMARY KEY, day date NOT NULL, merchant text NOT NULL, app_id text NOT NULL,
        channel_count int NOT NULL, local_count int NOT NULL, differences jsonb NOT NULL,
        created_at timestamptz(6) NOT NULL DEFAULT now())""")
    op.execute("""CREATE TABLE bill_reviews (
        report uuid REFERENCES bill_reports(id), position integer NOT NULL,
        stage text CHECK(stage IN ('claim','verify')), actor uuid NOT NULL REFERENCES users(id),
        note text NOT NULL, created_at timestamptz(6) NOT NULL DEFAULT now(),
        PRIMARY KEY(report,position,stage))""")
    for table in ("payout_instructions", "channel_times", "bill_reports", "bill_reviews"):
        op.execute(f"""CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table}
        FOR EACH ROW EXECUTE FUNCTION prevent_financial_record_mutation()""")


def downgrade():
    raise RuntimeError("Preserve payout evidence and recover from verified backups")
