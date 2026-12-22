"""Immutable, single-tenant database identity, including restored copies."""

from alembic import op

revision = "20261223_tenant"
down_revision = "20261222_commerce"


def upgrade():
    op.execute("""CREATE TABLE tenant_binding (
      singleton boolean PRIMARY KEY DEFAULT true,
      tenant_id varchar(48) NOT NULL,
      bound_at timestamptz(6) NOT NULL DEFAULT now(),
      CONSTRAINT tenant_singleton CHECK (singleton),
      CONSTRAINT tenant_name_valid CHECK (tenant_id ~ '^[a-z][a-z0-9-]{1,47}$')
    )""")
    op.execute("""CREATE TRIGGER tenant_binding_immutable BEFORE UPDATE OR DELETE ON tenant_binding
        FOR EACH ROW EXECUTE FUNCTION prevent_financial_record_mutation()""")


def downgrade():
    raise RuntimeError("Tenant identity must be preserved")
