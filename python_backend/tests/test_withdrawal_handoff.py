import asyncio

import httpx
import pytest
from sqlalchemy import func, select, update
from test_financial_lifecycle import SETTINGS, notice, seed, token
from test_second_review_regressions import admins, payout

from app.factory import create_app
from app.models import Order, User, UserRole, WalletMovement
from app.payments import accept_payment_notice
from app.reconciliation import reconcile
from app.withdrawals import review_withdrawal


def authorization(user, role="admin"):
    return {"Authorization": "Bearer " + token(user.id, role)}


@pytest.mark.asyncio
async def test_handoff_preserves_hold_and_records_final_channel_outcome_once(postgres):
    seller, _, order = await seed(postgres)
    await accept_payment_notice(notice(order), postgres)
    item = await payout(postgres, seller, "10.00")
    prior, successor = await admins(postgres)
    await review_withdrawal(item.id, prior.id, "start", None, postgres)
    path = f"/api/admin/withdrawals/{item.id}"
    body = {"expectedVersion": 1, "channelCheck": "inquiry-test-01", "reason": "Channel checked"}
    transport = httpx.ASGITransport(app=create_app(SETTINGS, session_factory=postgres))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        headers = authorization(successor)
        assert (
            await client.post(path + "/takeover", json=body, headers=headers)
        ).status_code == 409
        async with postgres() as session, session.begin():
            third = User(role=UserRole.ADMIN)
            session.add(third)
            await session.execute(update(User).where(User.id == prior.id).values(is_active=False))
        details = (await client.get(path + "/payout-review-details", headers=headers)).json()
        assert details["canTakeOver"] and not details["canReview"]
        responses = await asyncio.gather(
            *(
                client.post(path + "/takeover", json=body, headers=authorization(admin))
                for admin in (successor, third)
            )
        )
        assert sorted(r.status_code for r in responses) == [200, 409]
        winner, loser = (successor, third) if responses[0].is_success else (third, successor)
        headers = authorization(winner)
        retry = await client.post(path + "/takeover", json=body, headers=headers)
        assert retry.status_code == 200 and retry.json()["version"] == 2
        details = (await client.get(path + "/payout-review-details", headers=headers)).json()
        assert details["status"] == "processing" and details["frozenBalance"] == "10.00"
        assert details["history"][-1]["previousClaimantId"] == str(prior.id)
        assert details["history"][-1]["actorId"] == str(winner.id)
        confirm = {
            "action": "confirm",
            "transferReference": "test-paid-handoff",
            "expectedVersion": 2,
        }
        assert (
            await client.post(path + "/review", headers=authorization(loser), json=confirm)
        ).status_code == 409
        for _ in range(2):
            assert (
                await client.post(path + "/review", headers=headers, json=confirm)
            ).status_code == 200
        details = (await client.get(path + "/payout-review-details", headers=headers)).json()
        assert details["status"] == "paid"
        assert (
            not details["payoutBlocked"] and not details["canReview"] and not details["canTakeOver"]
        )
    async with postgres() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(WalletMovement)
                .where(WalletMovement.business_id == str(item.id))
            )
            == 2
        )
    assert await reconcile(postgres) == []


@pytest.mark.asyncio
async def test_query_lookup_is_account_scoped_and_refund_hold_blocks_new_request(postgres):
    seller, _, order = await seed(postgres)
    other, _, _ = await seed(postgres)
    await accept_payment_notice(notice(order), postgres)
    key = "merchant/withdrawal/0007"
    item = await payout(postgres, seller, "5.00", key)
    async with postgres() as session, session.begin():
        await session.execute(update(Order).where(Order.id == order.id).values(refund_pending=True))
    transport = httpx.ASGITransport(app=create_app(SETTINGS, session_factory=postgres))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        prefix = "/api/agent/"
        headers = authorization(seller, "agent")
        own = await client.get(prefix + "withdrawal-intents", params={"key": key}, headers=headers)
        assert own.json()["id"] == str(item.id)
        unrelated = await client.get(
            prefix + "withdrawal-intents",
            params={"key": key},
            headers=authorization(other, "agent"),
        )
        assert unrelated.status_code == 404
        eligibility = (await client.get(prefix + "withdrawal-eligibility", headers=headers)).json()
        assert eligibility["balance"] == "65.00"
        assert eligibility["todayNetEarnings"] == "70.00"
        assert eligibility["blockReason"] == "REFUND_REVIEW_REQUIRED"
        new = await client.post(
            prefix + "withdrawals",
            headers=headers,
            json={
                "amount": "1.00",
                "accountId": str(item.account_id),
                "idempotencyKey": "another-intent",
            },
        )
        assert new.status_code == 409 and new.json()["code"] == "REFUND_REVIEW_REQUIRED"
        async with postgres() as session, session.begin():
            await session.execute(
                update(Order).where(Order.id == order.id).values(refund_pending=False)
            )
        restored = await client.get(prefix + "withdrawal-eligibility", headers=headers)
        assert restored.json()["blockReason"] is None
