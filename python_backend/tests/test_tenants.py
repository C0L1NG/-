"""Tenant boundary regressions use deliberately colliding IDs and session signing keys."""

import hashlib
import hmac
import time
import uuid
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from postgres_support import disposable_postgres
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from test_financial_lifecycle import SETTINGS, notice

from app.checkout import issue
from app.db import make_session_factory
from app.factory import create_app
from app.models import Order, PlatformWallet, User, UserRole, Wallet
from app.security import sign_token
from app.tenancy import verify_startup
from tools.migrate import guard_tenant


async def bound(factory, name):
    engine = factory.kw["bind"]
    async with engine.begin() as connection:
        schema = await connection.scalar(text("SELECT current_schema()"))
        await connection.execute(
            text("INSERT INTO tenant_binding(tenant_id) VALUES (:tenant)"), {"tenant": name}
        )
    url = engine.url.set(query={"schema": schema}).render_as_string(hide_password=False)
    return make_session_factory(url, tenant_id=name), url


@pytest.mark.asyncio
async def test_same_ids_distinct_tenants(postgres):
    async with disposable_postgres() as second:
        (first, engine1), _ = await bound(postgres, "tenant-a")
        (other, engine2), _ = await bound(second, "tenant-b")
        try:
            owner, agent, order_id = [uuid.uuid4() for _ in range(3)]
            apps = []
            sessions = []
            for idx, (name, factory) in enumerate([("tenant-a", first), ("tenant-b", other)]):
                settings = replace(
                    SETTINGS,
                    tenant_id=name,
                    api_origin=f"https://{name}.example.com",
                    payment_webhook_secret=str(idx) * 40,
                )
                async with factory.begin() as db:
                    db.add_all(
                        [
                            User(id=owner, role=UserRole.ADMIN, login_name="same-admin"),
                            User(id=agent, referral_code="SAME", wechat_open_id="same-buyer"),
                        ]
                    )
                    await db.flush()
                    order = Order(
                        id=order_id,
                        order_no="same-order",
                        customer_id="customer",
                        promoter_id=agent,
                        total_amount=Decimal("250.00"),
                        profit_amount=Decimal("100.00"),
                    )
                    db.add_all([Wallet(user_id=agent), order])
                app = create_app(settings, session_factory=factory)
                apps.append(app)
                request = SimpleNamespace(app=app)
                sessions.append(
                    [
                        sign_token(uid, request, role)
                        for uid, role in [(agent, UserRole.AGENT), (owner, UserRole.ADMIN)]
                    ]
                )
                await verify_startup(factory, name)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=apps[1]), base_url="https://tenant-b.example.com"
            ) as c:
                for i, role in enumerate(["agent", "admin"]):
                    endpoint = "/api/" + role + "/overview"
                    assert (
                        await c.get(endpoint, headers={"authorization": "Bearer " + sessions[0][i]})
                    ).status_code == 401
                    own = {"authorization": "Bearer " + sessions[1][i]}
                    assert (await c.get(endpoint, headers=own)).status_code == 200
                    for wrong in [
                        {"X-Folio-Tenant": "tenant-a"},
                        {"Host": "tenant-a.example.com"},
                        {"X-Tenant-ID": "tenant-b"},
                        {"Host": "api:3000"},
                    ]:
                        assert (await c.get(endpoint, headers={**own, **wrong})).status_code == 421
                    assert (
                        await c.get(
                            endpoint,
                            headers={**own, "Host": "api:3000", "X-Folio-Tenant": "tenant-b"},
                        )
                    ).status_code == 200
                grant = issue(order, apps[0].state.settings)
                assert (
                    await c.post("/api/payments/checkout/status", json={"ticket": grant})
                ).status_code == 401
                body = notice(order).model_dump_json().encode()
                ts = str(int(time.time()))
                for i, app in enumerate(apps):
                    sig = hmac.new(
                        app.state.settings.payment_webhook_secret.encode(),
                        ts.encode() + b"." + body,
                        hashlib.sha256,
                    ).hexdigest()
                    result = await c.post(
                        "/api/payments/webhook",
                        content=body,
                        headers={"X-Payment-Timestamp": ts, "X-Payment-Signature": sig},
                    )
                    assert result.status_code == (401 if i == 0 else 200), result.text
            for factory, total in [(first, 0), (other, 100)]:
                async with factory() as db:
                    assert await db.scalar(select(PlatformWallet.balance)) == Decimal(
                        total
                    ) * Decimal("0.30")
                    assert await db.scalar(select(Wallet.balance)) == Decimal(total) * Decimal(
                        "0.70"
                    )
        finally:
            await engine1.dispose()
            await engine2.dispose()


@pytest.mark.asyncio
async def test_connection_cannot_reuse_foreign_database(postgres):
    (valid, engine), url = await bound(postgres, "shop-a")
    try:
        await verify_startup(valid, "shop-a")
        with pytest.raises(ValueError):
            await verify_startup(valid, "shop-b")
        for tenant in ("shop-b", ""):
            invalid, wrong = make_session_factory(url, tenant_id=tenant)
            try:
                with pytest.raises(ValueError, match="binding mismatch"):
                    async with invalid() as db:
                        await db.scalar(text("SELECT 1"))
            finally:
                await wrong.dispose()
        for action in [
            "UPDATE tenant_binding SET tenant_id='shop-b'",
            "DELETE FROM tenant_binding",
        ]:
            with pytest.raises(DBAPIError):
                async with valid.begin() as db:
                    await db.execute(text(action))
        async with engine.begin() as connection:
            with pytest.raises(ValueError, match="another tenant"):
                await guard_tenant(connection, "shop-b", "bind-tenant", "shop-b")
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_existing_database_requires_explicit_ownership(postgres):
    async with postgres.kw["bind"].begin() as conn:
        for action, confirm in [("upgrade", None), ("bind-tenant", "other"), ("bind-tenant", None)]:
            with pytest.raises(ValueError):
                await guard_tenant(conn, "shop-a", action, confirm)
        assert await guard_tenant(conn, "shop-a", "bind-tenant", "shop-a")
        assert not await conn.scalar(text("SELECT count(*) FROM tenant_binding"))


@pytest.mark.asyncio
async def test_upgrade_preserves_legacy_account_and_prevents_reassignment(monkeypatch):
    import os

    from tools.migrate import run
    from tools.test_database import temporary_database

    if not os.getenv("TEST_DATABASE_URL"):
        pytest.skip("Requires a disposable PostgreSQL database")
    async with temporary_database("20261222_commerce") as legacy:
        uid = uuid.uuid4()
        async with legacy.begin() as db:
            schema = await db.scalar(text("SELECT current_schema()"))
            db.add(User(id=uid, referral_code="LEGACY"))
        url = (
            legacy.kw["bind"]
            .url.set(query={"schema": schema})
            .render_as_string(hide_password=False)
        )
        monkeypatch.setenv("MIGRATION_DATABASE_URL", url)
        monkeypatch.setenv("APP_ENV", "production")
        monkeypatch.setenv("TENANT_ID", "shop-a")
        with pytest.raises(ValueError, match="explicit bind-tenant"):
            await run("upgrade")
        with pytest.raises(ValueError, match="confirmation"):
            await run("bind-tenant", "shop-b")
        await run("bind-tenant", "shop-a")
        await run("check")
        monkeypatch.setenv("TENANT_ID", "shop-b")
        with pytest.raises(ValueError, match="another tenant"):
            await run("bind-tenant", "shop-b")
        factory, engine = make_session_factory(url, tenant_id="shop-a")
        try:
            async with factory() as db:
                assert (await db.get(User, uid)).referral_code == "LEGACY"
        finally:
            await engine.dispose()
