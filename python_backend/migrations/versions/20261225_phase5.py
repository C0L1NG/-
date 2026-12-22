"""Expire release approvals and correlate reconciliation evidence."""

from alembic import op

revision = "20261225_phase5"
down_revision = "20261224_guard"


def upgrade():
    op.execute(
        "CREATE INDEX operator_dispatch_target ON operator_audit(target) WHERE operation='transfer.dispatch'"
    )
    op.execute("ALTER TABLE operator_audit ADD COLUMN reason text")
    op.execute("ALTER TABLE transfer_jobs ADD COLUMN replacement_epoch uuid")
    op.execute("ALTER TABLE transfer_jobs ADD COLUMN replacement_fingerprint text")
    op.execute("ALTER TABLE transfer_jobs ADD COLUMN replacement_at timestamptz")
    op.execute("ALTER TABLE payout_gate ADD COLUMN first_at timestamptz")
    op.execute("ALTER TABLE bill_reviews ADD COLUMN case_id text")
    op.execute("ALTER TABLE checkout_intents ADD COLUMN query_version integer NOT NULL DEFAULT 0")
    op.execute("CREATE UNIQUE INDEX bill_case_stage ON bill_reviews(case_id,stage)")
    op.execute(
        "UPDATE payout_gate SET epoch=gen_random_uuid(),revision=NULL,heartbeat=NULL,first_admin=NULL,second_admin=NULL,snapshot=NULL,prepared_at=NULL"
    )
