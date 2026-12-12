"""Scope payout identities and preserve reconciliation ownership changes."""

from alembic import op

revision = "20261212_finance_scope"
down_revision = "20261209_withdrawal_handoff"


def upgrade():
    op.execute("ALTER TABLE payout_accounts ADD COLUMN account_scope varchar(20)")
    # Current roles cannot establish who verified an old destination. Only a
    # single, consistent historical scope can be carried forward automatically.
    op.execute("""
        UPDATE payout_accounts a SET account_scope = evidence.scope
        FROM (
          SELECT account_id, min(user_id::text)::uuid AS user_id, min(account_scope) AS scope
          FROM withdrawals GROUP BY account_id
          HAVING count(DISTINCT user_id) = 1 AND count(DISTINCT account_scope) = 1
        ) evidence
        WHERE a.id = evidence.account_id AND a.user_id = evidence.user_id
    """)
    op.execute("""
        UPDATE payout_accounts SET account_scope = 'unassigned', status = 'retired'
        WHERE account_scope IS NULL
    """)
    op.execute("""
        ALTER TABLE payout_accounts ALTER COLUMN account_scope SET NOT NULL,
        ADD CONSTRAINT payout_accounts_scope_check CHECK (
          account_scope IN ('platform','agent') OR
          (account_scope = 'unassigned' AND status = 'retired'))
    """)
    op.execute("""
        CREATE FUNCTION enforce_payout_scope() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE owner_scope text;
        BEGIN
          IF TG_OP = 'UPDATE' THEN
            IF OLD.account_scope IS DISTINCT FROM NEW.account_scope THEN
              RAISE EXCEPTION 'Payout scope is immutable';
            END IF;
          ELSE
            SELECT CASE WHEN role = 'admin' THEN 'platform' ELSE 'agent' END
            INTO owner_scope FROM users WHERE id = NEW.user_id FOR SHARE;
            NEW.account_scope := coalesce(NEW.account_scope, owner_scope);
            IF NEW.account_scope IS DISTINCT FROM owner_scope THEN
              RAISE EXCEPTION 'Payout scope does not match role';
            END IF;
          END IF;
          RETURN NEW;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER enforce_payout_scope BEFORE INSERT OR UPDATE OF account_scope
        ON payout_accounts FOR EACH ROW EXECUTE FUNCTION enforce_payout_scope()
    """)
    # Unassigned historical accounts must remain readable for in-flight payouts.
    # Enforce the scope on new destinations without rewriting historical links.
    op.execute("""
        CREATE FUNCTION check_withdrawal_destination() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'UPDATE' THEN
            IF (NEW.user_id, NEW.account_id, NEW.account_scope)
               IS DISTINCT FROM (OLD.user_id, OLD.account_id, OLD.account_scope) THEN
              RAISE EXCEPTION 'Withdrawal destination is immutable';
            END IF;
          ELSIF NOT EXISTS (
            SELECT 1 FROM payout_accounts
            WHERE id = NEW.account_id AND user_id = NEW.user_id
              AND account_scope = NEW.account_scope AND verified AND status = 'active'
            FOR SHARE
          ) THEN
            RAISE EXCEPTION 'Withdrawal destination is not verified for this scope';
          END IF;
          RETURN NEW;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER check_withdrawal_destination
        BEFORE INSERT OR UPDATE OF user_id, account_id, account_scope
        ON withdrawals FOR EACH ROW EXECUTE FUNCTION check_withdrawal_destination()
    """)
    for status in ("active", "pending"):
        name = f"payout_accounts_{status}_key"
        op.drop_index(name, table_name="payout_accounts")
        columns = ["user_id", "account_scope", "provider"]
        if status == "pending":
            columns.append("account_reference")
        op.create_index(
            name, "payout_accounts", columns, unique=True, postgresql_where=f"status = '{status}'"
        )
    op.create_index(
        "withdrawals_owner_scope_idx",
        "withdrawals",
        ["user_id", "account_scope", "created_at", "id"],
    )
    op.execute("""
        CREATE TABLE reconciliation_claims (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          case_id varchar(64) NOT NULL REFERENCES reconciliation_cases(id) ON DELETE RESTRICT,
          previous_owner_id uuid REFERENCES users(id) ON DELETE RESTRICT,
          actor_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
          created_at timestamptz(6) NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    op.create_index(
        "reconciliation_claims_case_idx", "reconciliation_claims", ["case_id", "created_at"]
    )
    op.execute("""
        CREATE TRIGGER reconciliation_claims_append_only BEFORE UPDATE OR DELETE ON reconciliation_claims
        FOR EACH ROW EXECUTE FUNCTION prevent_financial_record_mutation()
    """)


def downgrade():
    raise RuntimeError("Keep the scoped payout identities and claim history")
