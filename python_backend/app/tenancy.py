"""A tenant owns one PostgreSQL database. No request selects a connection or schema."""

import os
import re
from urllib.parse import urlsplit

from sqlalchemy import text


def tenant_name(value, production=False):
    if not value and not production:
        return ""
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,47}", value):
        raise ValueError("Set TENANT_ID to the tenant's permanent Compose project name")
    return value


def configured_tenant():
    mode = os.getenv("APP_ENV", "development")
    if mode not in {"development", "production"}:
        raise ValueError("Invalid APP_ENV")
    return tenant_name(os.getenv("TENANT_ID", ""), mode == "production")


def origin_host(origin):
    parsed = urlsplit(origin)
    if (
        not parsed.hostname
        or origin != "https://" + parsed.hostname
        or not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", parsed.hostname)
    ):
        raise ValueError("API_ORIGIN must be an HTTPS origin with a dedicated hostname")
    return parsed.hostname


def valid_ingress(request, settings):
    if not settings.tenant_id:
        return True
    headers = request.headers
    hosts = headers.getlist("host")
    if len(hosts) != 1:
        return False
    host = hosts[0].lower()
    if any(h in headers for h in ("x-tenant-id", "x-tenant", "x-tenant-slug")):
        return False
    expected = origin_host(settings.api_origin)
    tenant = headers.getlist("x-folio-tenant")
    if host == "api:3000":
        return tenant == [settings.tenant_id]
    if tenant and tenant != [settings.tenant_id]:
        return False
    if host == "127.0.0.1:3000" and request.url.path in {"/health/live", "/health/ready"}:
        return True
    return host in (expected, expected + ":443")


async def check_database(connection, expected):
    # Executed on the raw asyncpg connection, before SQLAlchemy starts a transaction.
    # Development and test databases may be empty before the initial migration.
    if not expected and not await connection.fetchval(
        "SELECT to_regclass('tenant_binding') IS NOT NULL"
    ):
        return
    actual = await connection.fetchval("SELECT tenant_id FROM tenant_binding WHERE singleton")
    if (actual or "") != expected:
        raise ValueError("Database tenant binding mismatch")


async def verify_startup(factory, tenant, production=False):
    if not tenant:
        return
    from .migrations import HEAD

    async with factory() as db:
        if production:
            await verify_runtime_role(db)
        row = (
            await db.execute(
                text(
                    "SELECT tenant_id,version_num FROM tenant_binding CROSS JOIN alembic_version WHERE singleton"
                )
            )
        ).one_or_none()
        if row is None or tuple(row) != (tenant, HEAD):
            raise ValueError("Tenant database or migration version mismatch")


async def verify_runtime_role(db):
    safe = await db.scalar(
        text("""
        SELECT current_user='commission_app'
           AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
           AND NOT has_schema_privilege('public','CREATE')
           AND NOT has_table_privilege('tenant_binding','INSERT,UPDATE,DELETE,TRUNCATE')
           AND NOT EXISTS(SELECT FROM pg_auth_members WHERE member=pg_roles.oid)
        FROM pg_roles WHERE rolname=current_user
    """)
    )
    if safe is not True:
        raise ValueError("Unsafe production database role")
