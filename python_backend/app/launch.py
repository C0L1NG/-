"""Read-only launch checks, executed inside the deployed API container."""

import asyncio
import base64
import sys

from sqlalchemy import select, text

from .config import Settings
from .controls import mfa_keys
from .db import begin_read_snapshot, make_session_factory
from .models import User, UserRole
from .reconciliation import reconcile
from .tenancy import verify_startup


def password_ready(row):
    if not row.login_name or not row.login_name.strip():
        return False
    try:
        scheme, salt, digest = (row.password_hash or "").split("$")
        return scheme == "scrypt" and all(
            len(base64.b64decode(part, altchars=b"-_", validate=True)) == size
            for part, size in ((salt, 16), (digest, 64))
        )
    except (ValueError, TypeError):
        return False


async def check_operators(db, settings):
    keys = set(mfa_keys(settings.admin_mfa_json))
    rows = list(
        await db.scalars(select(User).where(User.role == UserRole.ADMIN, User.is_active.is_(True)))
    )
    active = {str(row.id) for row in rows}
    if active != keys or len(active) < 3:
        raise ValueError("admin_enrollment")
    if any(
        not password_ready(row)
        and not (
            row.wechat_open_id
            and row.wechat_open_id.strip()
            and settings.admin_wechat_app_id
            and settings.admin_wechat_app_secret
        )
        for row in rows
    ):
        raise ValueError("admin_login_method")


async def verify(settings):
    if not settings.production:
        raise ValueError("production_mode")
    factory, engine = make_session_factory(settings.database_url, tenant_id=settings.tenant_id)
    try:
        await verify_startup(factory, settings.tenant_id, True)
        async with factory() as db:
            await begin_read_snapshot(db)
            await check_operators(db, settings)
            if not await db.scalar(
                text("""
                SELECT has_table_privilege('commission_logs','INSERT')
                  AND has_table_privilege('operator_audit','INSERT')
                  AND has_table_privilege('transfer_jobs','UPDATE')
                  AND has_table_privilege('checkout_intents','UPDATE')
                  AND has_table_privilege('payout_gate','UPDATE')
                  AND has_table_privilege('payout_instructions','INSERT')
                  AND has_table_privilege('channel_times','INSERT')
                  AND NOT EXISTS (
                    SELECT 1 FROM unnest(ARRAY['wallet_movements','withdrawal_actions','commission_logs',
                        'platform_commission_logs','operator_audit','payout_reviews','payout_instructions','channel_times','bill_reports','bill_reviews']) AS t
                    WHERE has_table_privilege(t,'UPDATE,DELETE,TRUNCATE'))
            """)
            ):
                raise ValueError("runtime_grants")
            if await db.scalar(
                text("SELECT EXISTS(SELECT FROM payout_accounts WHERE account_scope='unassigned')")
            ):
                raise ValueError("payout_scope")
        if await reconcile(factory):
            raise ValueError("ledger_reconciliation")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(verify(Settings.from_env()))
    except Exception as exc:
        print(
            "Readiness check failed:",
            str(exc) if isinstance(exc, ValueError) else type(exc).__name__,
            file=sys.stderr,
        )
        sys.exit(1)
    print("Tenant binding, operators, role and financial reconciliation verified")
