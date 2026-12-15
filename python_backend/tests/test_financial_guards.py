import asyncio
import hashlib
import os
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from test_finance_scope import api, auth
from test_financial_lifecycle import notice, seed
from test_second_review_regressions import admins, payout

from app.binding import bind_direct_parent
from app.errors import APIError
from app.migrations import upgrade_connection
from app.models import Order, PaymentInbox, PayoutAccount, Wallet, WalletMovement, Withdrawal
from app.operations import persist_reconciliation
from app.payments import accept_payment_notice
from app.queries.admin_network import network_page
from app.reconciliation import reconcile
from app.withdrawals import review_withdrawal
from tools.test_database import temporary_database

pytestmark = pytest.mark.asyncio


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="needs disposable PostgreSQL")
async def test_ambiguous_merchant_verification_is_never_inherited():
    async with temporary_database("20261209_withdrawal_handoff") as f:
        owner, checker = await admins(f)
        async with f.begin() as s:
            bank = await s.scalar(
                text("""INSERT INTO payout_accounts(user_id,provider,label,account_reference,verified,verified_by,verification_reference,status)
            VALUES (:owner,'bank','Merchant','vault_merchant_001',true,:checker,'merchant-only','active') RETURNING id"""),
                dict(owner=owner.id, checker=checker.id),
            )
        async with f.begin() as s:
            await s.execute(
                text(
                    "UPDATE users SET role='agent',referral_code='downshift',token_version=1 WHERE id=:owner"
                ),
                dict(owner=owner.id),
            )
            await s.execute(
                text("""INSERT INTO withdrawals(user_id,account_id,account_scope,amount,idempotency_key,status,rejection_reason)
             VALUES (:owner,:bank,'agent',3,'agent-only-rejected','rejected','not approved')"""),
                dict(owner=owner.id, bank=bank),
            )
        async with f.kw["bind"].begin() as conn:
            await conn.run_sync(upgrade_connection, "20261212_finance_scope")
            await conn.run_sync(upgrade_connection)
        async with f() as s:
            assert (await s.get(PayoutAccount, bank)).status == "retired"
            assert (await s.scalar(select(Withdrawal))).account_id == bank
        async with api(f) as c:
            r = await c.post(
                "/api/agent/withdrawals",
                headers=auth(owner, "agent", 1),
                json={
                    "amount": "5.00",
                    "accountId": str(bank),
                    "idempotencyKey": "after-migration-001",
                },
            )
            assert r.status_code == 409 and r.json()["code"] == "VERIFIED_PAYOUT_ACCOUNT_REQUIRED"


@pytest.mark.parametrize("drift", ["missing", "partial", "wrong_wallet", "released"])
async def test_amount_is_immutable_and_missing_hold_does_not_borrow(postgres, drift):
    seller, _, order = await seed(postgres)
    await accept_payment_notice(notice(order), postgres)
    w = await payout(postgres, seller, "10.00")
    actor, _ = await admins(postgres)
    with pytest.raises(DBAPIError, match="immutable"):
        async with postgres.begin() as s:
            await s.execute(
                update(Withdrawal).where(Withdrawal.id == w.id).values(amount=Decimal("15"))
            )
    async with postgres.begin() as s:
        bad = Withdrawal(
            user_id=seller.id,
            account_id=w.account_id,
            account_scope="agent",
            amount=Decimal("5.00"),
            idempotency_key="missing-hold",
        )
        s.add(bad)
        await s.flush()
        if drift != "missing":
            amount = Decimal(3 if drift == "partial" else 5)
            kinds = (
                ["withdrawal_hold", "withdrawal_release"]
                if drift == "released"
                else ["withdrawal_hold"]
            )
            for kind in kinds:
                frozen = amount if kind == "withdrawal_hold" else -amount
                s.add(
                    WalletMovement(
                        account_key="platform" if drift == "wrong_wallet" else str(seller.id),
                        user_id=None if drift == "wrong_wallet" else seller.id,
                        business_id=str(bad.id),
                        kind=kind,
                        amount=amount,
                        balance_delta=-frozen,
                        frozen_delta=frozen,
                        debt_delta=0,
                        earned_delta=0,
                    )
                )
    async with api(postgres) as c:
        details = (
            await c.get(
                f"/api/admin/withdrawals/{bad.id}/payout-review-details", headers=auth(actor)
            )
        ).json()
        assert details["movementMismatch"] and not details["canReview"]
    for action in ("start", "reject"):
        with pytest.raises(APIError, match="ACCOUNT_RECONCILIATION_REQUIRED"):
            await review_withdrawal(bad.id, actor.id, action, "review-test", postgres)
    async with postgres() as s:
        assert (
            await s.scalar(select(Wallet.frozen_balance).where(Wallet.user_id == seller.id)) == 10
        )
    await review_withdrawal(w.id, actor.id, "start", None, postgres)


@pytest.mark.parametrize("processing", [True, False])
async def test_drift_blocks_review_and_keeps_channel_evidence(postgres, processing):
    seller, _, order = await seed(postgres)
    await accept_payment_notice(notice(order), postgres)
    actor, other = await admins(postgres)
    w = await payout(postgres, seller, "10.00")
    if processing:
        await review_withdrawal(w.id, actor.id, "start", None, postgres)
    async with postgres.begin() as s:
        await s.execute(
            update(Withdrawal)
            .where(Withdrawal.id == w.id)
            .values(
                **(
                    {"reviewed_by": other.id}
                    if processing
                    else {"payout_reference": "unexpected-001"}
                )
            )
        )
    assert await reconcile(postgres)
    async with api(postgres) as c:
        path = f"/api/admin/withdrawals/{w.id}"
        details = (await c.get(path + "/payout-review-details", headers=auth(actor))).json()
        assert details["historyMismatch"] and details["payoutBlocked"] and not details["canReview"]
        review = await c.post(
            path + "/review",
            headers=auth(actor),
            json={
                "action": "confirm" if processing else "start",
                "transferReference": "channel-001",
            },
        )
        assert review.status_code == 409
        body = {"channelReference": "channel-001", "reason": "Different claimant observed"}
        result = await c.post(path + "/evidence", headers=auth(actor), json=body)
        assert result.status_code == 200
        assert (
            await c.post(path + "/evidence", headers=auth(actor), json=body)
        ).json() == result.json()
    assert await reconcile(postgres)


async def test_duplicate_refund_across_orders_requires_audited_resolution(postgres):
    actor, _ = await admins(postgres)
    agent, _, first = await seed(postgres)
    _, _, other = await seed(postgres)
    for order in (first, other):
        await accept_payment_notice(notice(order), postgres)
    one = notice(first, "refunded")
    two = notice(other, "refunded").model_copy(update={"transactionId": one.transactionId})
    outcomes = await asyncio.gather(
        *(accept_payment_notice(n, postgres) for n in (one, two)), return_exceptions=True
    )
    assert (
        len([r for r in outcomes if isinstance(r, APIError) and r.code == "REFUND_ORDER_CONFLICT"])
        == 1
    )
    async with postgres() as s:
        failed = await s.scalar(select(PaymentInbox).where(PaymentInbox.status == "failed"))
        assert failed.attempts == 1
        issues = await reconcile(postgres)
        issue = next(issue for issue in issues if "refund conflict" in issue)
        await persist_reconciliation(postgres, issues)
        losing = two if failed.event_id == two.eventId else one
        assert (await s.get(Order, losing.orderId)).refund_pending
    async with api(postgres) as c:
        path = f"/api/admin/payment-events/{failed.id}/resolve"
        body = {
            "channelReference": "channel-query-01",
            "reason": "Provider confirms refund belongs to other order",
        }
        review = f"/api/admin/payment-events/{failed.id}/resolution"
        case = hashlib.sha256(issue.encode()).hexdigest()
        assert (
            await c.post(f"/api/admin/reconciliation-cases/{case}/acknowledge", headers=auth(actor))
        ).status_code == 200
        detail = (await c.get(review, headers=auth(actor))).json()
        assert detail["owningOrderId"] != str(losing.orderId)
        assert detail["handler"] == actor.display_name and int(detail["elapsedMinutes"]) >= 0
        assert (await c.post(path, headers=auth(agent, "agent"), json=body)).status_code == 401
        results = await asyncio.gather(
            *(c.post(path, headers=auth(actor), json=body) for _ in range(2))
        )
        assert [r.status_code for r in results] == [200, 200]
        assert (
            await c.post(path, headers=auth(actor), json={**body, "reason": "changed"})
        ).status_code == 409
        receipt = (await c.get(review, headers=auth(actor))).json()
        assert (
            receipt["reason"] == body["reason"]
            and receipt["channelReference"] == body["channelReference"]
        )
    await accept_payment_notice(losing, postgres)
    async with postgres() as s:
        assert not (await s.get(Order, losing.orderId)).refund_pending
    assert await reconcile(postgres) == []


async def test_pre_binding_gmv_never_rolls_into_new_mentor(postgres):
    seller, _, first = await seed(postgres)
    mentor, _, _ = await seed(postgres)
    await accept_payment_notice(notice(first), postgres)
    await bind_direct_parent(seller.id, mentor.referral_code, postgres)
    async with postgres() as s:
        team = (await network_page(s, None, 1, 20, None, ""))["items"][0]
        assert team["teamGmv"] == team["teamPlatformContribution"] == "0.00"
    await accept_payment_notice(notice(first, "refunded"), postgres)
    async with postgres() as s:
        assert (await network_page(s, None, 1, 20, None, ""))["items"][0]["teamGmv"] == "0.00"


async def test_bank_pending_serializes_different_references(postgres):
    owner, _, _ = await seed(postgres)
    async with api(postgres) as c:

        async def submit(ref):
            return await c.post(
                "/api/agent/payout-accounts",
                headers=auth(owner, "agent"),
                json={"provider": "bank", "vaultReference": ref},
            )

        refs = ["vault_first00001", "vault_second0001"]
        responses = await asyncio.gather(*(submit(r) for r in refs))
        assert sorted(r.status_code for r in responses) == [200, 409]
        winner = next(i for i, r in enumerate(responses) if r.status_code == 200)
        assert (await submit(refs[winner])).json() == responses[winner].json()
        assert responses[1 - winner].json()["code"] == "PAYOUT_ACCOUNT_PENDING"


async def test_cross_month_reversal_uses_original_team(postgres, monkeypatch):
    _, mentor, order = await seed(postgres, has_parent=True)
    start, boundary, end = (datetime(2026, m, 1, tzinfo=timezone.utc) for m in [1, 2, 3])
    monkeypatch.setattr("app.payments.posting_time", AsyncMock(side_effect=[start, boundary]))
    await accept_payment_notice(notice(order), postgres)
    await accept_payment_notice(notice(order, "refunded"), postgres)
    async with postgres() as s:
        for period, sign in [((start, boundary), 1), ((boundary, end), -1), (None, 0)]:
            team = (await network_page(s, None, 1, 20, period, ""))["items"][0]
            assert team["id"] == str(mentor.id)
            assert Decimal(team["teamGmv"]) == sign * order.total_amount
            assert Decimal(team["teamPlatformContribution"]) == sign * Decimal("30.00")
