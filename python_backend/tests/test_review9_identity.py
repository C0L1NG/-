import asyncio

import httpx
import pytest
from sqlalchemy import func, select, text
from test_financial_lifecycle import SETTINGS, seed, token

from app.factory import create_app
from app.models import PayoutAccount, User, UserRole, Withdrawal


@pytest.mark.asyncio
@pytest.mark.parametrize("revocation", ["disable", "version"])
@pytest.mark.parametrize(
    "operation",
    [
        "account",
        "withdrawal",
        "bind",
        "admin_account",
        "admin_order",
        "admin_settle",
        "admin_retry",
        "admin_review",
        "admin_verify",
        "admin_reject",
        "admin_acknowledge",
    ],
)
async def test_revocation_wins_over_waiting_financial_write(postgres, revocation, operation):
    seller, _, order = await seed(postgres)
    actor = seller
    account_count = 0
    if operation.startswith("admin_"):
        async with postgres() as session, session.begin():
            actor = User(role=UserRole.ADMIN, wechat_open_id="admin-test")
            account = PayoutAccount(
                user_id=seller.id,
                provider="bank",
                account_reference="vault_review9",
                label="pending",
            )
            session.add_all([actor, account])
            await session.flush()
            account_count = 1
    paths = {
        "account": ("/api/agent/payout-accounts", {"provider": "wechat"}),
        "withdrawal": (
            "/api/agent/withdrawals",
            {"amount": "1.00", "accountId": str(seller.id), "idempotencyKey": "revocation-test"},
        ),
        "bind": ("/api/agent/bind-parent", {"referralCode": "missing"}),
    }
    if operation.startswith("admin_"):
        paths.update(
            {
                "admin_acknowledge": ("/api/admin/reconciliation-cases/missing/acknowledge", {}),
                "admin_account": ("/api/admin/payout-accounts", {"provider": "wechat"}),
                "admin_order": (
                    "/api/admin/orders",
                    {
                        "orderNo": "new",
                        "customerId": "customer",
                        "promoterId": str(seller.id),
                        "totalAmount": "100.00",
                        "profitAmount": "50.00",
                    },
                ),
                "admin_settle": (f"/api/admin/orders/{order.id}/settle", {}),
                "admin_retry": (f"/api/admin/payment-events/{order.id}/retry", {}),
                "admin_review": (f"/api/admin/withdrawals/{order.id}/review", {"action": "start"}),
                "admin_verify": (
                    f"/api/admin/payout-accounts/{account.id}/verify",
                    {"verificationReference": "verified-reference"},
                ),
                "admin_reject": (
                    f"/api/admin/payout-accounts/{account.id}/reject",
                    {"reason": "not-verified"},
                ),
            }
        )
    app = create_app(SETTINGS, session_factory=postgres)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        async with postgres() as blocker:
            await blocker.begin()
            user = await blocker.scalar(select(User).where(User.id == actor.id).with_for_update())
            path, body = paths[operation]
            pending = asyncio.create_task(
                client.post(
                    path,
                    json=body,
                    headers={
                        "Authorization": "Bearer "
                        + token(actor.id, "admin" if operation.startswith("admin_") else "agent")
                    },
                )
            )
            try:
                async with postgres() as observer:
                    for _ in range(200):
                        waiting = await observer.scalar(
                            text(
                                "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock' AND query LIKE '%users%'"
                            )
                        )
                        await observer.rollback()  # pg_stat_activity is cached per transaction.
                        if waiting:
                            break
                        await asyncio.sleep(0.01)
                    assert waiting, "Request must reach the locked identity before revocation"
                if revocation == "disable":
                    user.is_active = False
                else:
                    user.token_version += 1
                await blocker.commit()
                response = await asyncio.wait_for(pending, 5)
                assert response.status_code == 401, response.text
                assert response.json()["code"] == "SESSION_REVOKED"
            finally:
                await blocker.rollback()
                if not pending.done():
                    pending.cancel()
                    await asyncio.gather(pending, return_exceptions=True)
        async with postgres() as session:
            assert (
                await session.scalar(select(func.count()).select_from(PayoutAccount))
                == account_count
            )
            assert await session.scalar(select(func.count()).select_from(Withdrawal)) == 0
