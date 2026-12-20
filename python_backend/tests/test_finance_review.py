"""Regression cases for the financial and reporting review."""

import hashlib
import hmac
import time
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from test_finance_scope import api, auth
from test_financial_lifecycle import SETTINGS, notice, seed
from test_second_review_regressions import admins, payout

from app.binding import bind_direct_parent
from app.errors import APIError
from app.models import (
    Order,
    PaymentEvent,
    PaymentInbox,
    PayoutControl,
    PayoutDestinationAccess,
    Refund,
    User,
    WalletMovement,
)
from app.payments import accept_payment_notice, process_payment_inbox, retry_payment_inbox
from app.queries.admin_metrics import overview_totals
from app.queries.admin_network import network_page
from app.reconciliation import reconcile
from app.withdrawals import review_withdrawal

pytestmark = pytest.mark.asyncio


async def test_masked_details_and_live_release(postgres):
    agent, _, order = await seed(postgres)
    await accept_payment_notice(notice(order), postgres)
    actor, other = await admins(postgres)
    item = await payout(postgres, agent, "10.00")
    path = f"/api/admin/withdrawals/{item.id}"
    async with api(postgres) as c:

        async def access(user=actor, v=1):
            return await c.post(
                path + "/destination", json={"expectedVersion": v}, headers=auth(user)
            )

        assert (await access(v=0)).status_code == 409
        await review_withdrawal(item.id, actor.id, "start", None, postgres)
        assert (await access(other)).status_code == 403
        assert (await access(v=0)).status_code == 409
        result = await access()
        assert result.status_code == 200, result.text
        assert "no-store" in result.headers["cache-control"]
        for route in ("/payout-details", "/payout-review-details"):
            masked = (await c.get(path + route, headers=auth(actor))).json()["accountReference"]
            assert masked == "••••" + result.json()["accountReference"][-4:]
        async with postgres() as db, db.begin():
            db.add(PayoutControl(user_id=agent.id, paused=True))
        assert (await access()).json()["code"] == "PAYOUT_SUSPENDED"
        async with postgres() as db, db.begin():
            (await db.get(PayoutControl, agent.id)).paused = False
        await accept_payment_notice(notice(order, "refunded"), postgres)
        assert (await access()).json()["code"] == "REFUND_DEBT_BLOCKS_PAYOUT"
        await review_withdrawal(item.id, actor.id, "confirm", "verified-transaction", postgres)
        assert (await access(v=2)).status_code == 409
    async with postgres() as db:
        log = (await db.scalars(select(PayoutDestinationAccess))).one()
        assert (log.actor_id, log.withdrawal_id, log.version) == (actor.id, item.id, 1)


async def test_lossless_numeric_json_and_signed_callback(postgres):
    agent, _, _ = await seed(postgres)
    actor, _ = await admins(postgres)
    headers = {**auth(actor), "Content-Type": "application/json"}
    async with api(postgres) as c:
        raw = (
            '{"orderNo":"decimal-test","customerId":"test","promoterId":"%s","totalAmount":90071992547409.93,"profitAmount":123456.000000000001}'
            % agent.id
        )
        assert (await c.post("/api/admin/orders", headers=headers, content=raw)).status_code in (
            400,
            422,
        )
        res = await c.post(
            "/api/admin/orders",
            headers=headers,
            content=raw.replace("123456.000000000001", "100.00"),
        )
        assert res.status_code == 201, res.text
        async with postgres() as db:
            current = await db.scalar(select(Order).where(Order.order_no == "decimal-test"))
            assert current.total_amount == Decimal("90071992547409.93")

        async def deliver(number):
            body = notice(current).model_dump_json().replace('"90071992547409.93"', number).encode()
            ts = str(int(time.time()))
            sig = hmac.new(
                SETTINGS.payment_webhook_secret.encode(), ts.encode() + b"." + body, hashlib.sha256
            ).hexdigest()
            return await c.post(
                "/api/payments/webhook",
                content=body,
                headers={"x-payment-timestamp": ts, "x-payment-signature": sig},
            )

        assert (await deliver("123456.000000000001")).status_code == 400
        assert (await deliver("90071992547409.93")).status_code == 200


async def test_exhausted_early_refund_closed_atomically(postgres):
    _, _, order = await seed(postgres)
    refund = notice(order, "refunded")
    with pytest.raises(APIError, match="ORDER_NOT_PAID"):
        await accept_payment_notice(refund, postgres)
    async with postgres() as db, db.begin():
        receipt = await db.scalar(select(PaymentInbox))
        receipt.attempts = 20
    assert (await accept_payment_notice(notice(order), postgres))["status"] == "refunded"
    async with postgres() as db:
        row = await db.get(PaymentInbox, receipt.id)
        assert row.status == "processed" and not row.last_error and row.processed_at
        assert sorted(await db.scalars(select(PaymentEvent.event_type))) == ["paid", "refunded"]
        assert await db.scalar(select(func.count()).select_from(Refund)) == 1
    assert (await retry_payment_inbox(postgres))["attempted"] == 0
    assert (await process_payment_inbox(receipt.id, postgres))["status"] == "already_processed"
    assert await reconcile(postgres) == []


@pytest.mark.parametrize(
    "kind,sign", [("refund", 1), ("commission", -1), ("withdrawal_release", -1)]
)
async def test_debt_cannot_exceed_posting(postgres, kind, sign):
    async with postgres() as db:
        with pytest.raises(IntegrityError, match="wallet_movements_direction_check"):
            db.add(
                WalletMovement(
                    account_key="platform",
                    kind=kind,
                    business_id="out-of-bounds",
                    amount=10,
                    balance_delta=Decimal("0.01") * sign,
                    debt_delta=Decimal("10.01") * sign,
                    earned_delta=-10 * sign,
                    frozen_delta=0,
                )
            )
            await db.flush()


async def test_late_binding_preserves_prior_period_and_refund(postgres):
    seller, _, order = await seed(postgres)
    await accept_payment_notice(notice(order), postgres)
    async with postgres() as db, db.begin():
        db.add(User(referral_code="first-mentor"))
    await bind_direct_parent(seller.id, "first-mentor", postgres)
    async with postgres() as db:
        result = await network_page(db, None, 1, 20, None, "", detailed=True)
        assert result["items"][0]["teamGmv"] == "0.00"
        assert (
            result["independentGmv"] == "250.00"
            and result["independentPlatformContribution"] == "30.00"
        )
        assert result["independentGmv"] == (await overview_totals(db, "all"))["totalGmv"]
    await accept_payment_notice(notice(order, "refunded"), postgres)
    async with postgres() as db:
        at = (await db.scalar(select(Refund))).created_at
        result = await network_page(
            db, None, 1, 20, (at, at + timedelta(days=1)), "", detailed=True
        )
        assert result["independentGmv"] == "-250.00"
        assert result["independentPlatformContribution"] == "-30.00"
        assert (await network_page(db, None, 1, 20, None, "", detailed=True))[
            "independentGmv"
        ] == "0.00"
