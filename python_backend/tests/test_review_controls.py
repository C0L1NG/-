"""End-to-end regressions for case ownership, upgraded destinations and paused payouts."""

import asyncio
import os
from decimal import Decimal

import pytest
from sqlalchemy import select, update
from test_finance_scope import api, auth
from test_financial_lifecycle import notice, seed
from test_second_review_regressions import admins, payout

from app.errors import APIError
from app.migrations import upgrade_connection
from app.models import (
    Order,
    PaymentInbox,
    PaymentStatus,
    PayoutControl,
    ReconciliationCase,
    User,
    Withdrawal,
)
from app.operations import persist_reconciliation
from app.payments import accept_payment_notice, process_payment_inbox, retry_payment_inbox
from app.payout_accounts import decide_payout_account, save_payout_account
from app.reconciliation import reconcile
from app.wallets import move_account
from app.withdrawals import request_withdrawal, review_withdrawal
from tools.test_database import temporary_database

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("kind", ["paid", "refunded"])
async def test_only_current_reviewer_can_release_quarantine(postgres, kind):
    a, b = await admins(postgres)
    _, _, o1 = await seed(postgres)
    _, _, o2 = await seed(postgres)
    if kind == "refunded":
        for o in [o1, o2]:
            await accept_payment_notice(notice(o), postgres)
    one = notice(o1, kind)
    two = notice(o2, kind).model_copy(update={"transactionId": one.transactionId})
    outcomes = await asyncio.gather(
        *(accept_payment_notice(x, postgres) for x in (one, two)), return_exceptions=True
    )
    code = "REFUND_ORDER_CONFLICT" if kind == "refunded" else "PAYMENT_ORDER_CONFLICT"
    assert sum(isinstance(r, APIError) and r.code == code for r in outcomes) == 1
    async with postgres() as s:
        event = await s.scalar(select(PaymentInbox).where(PaymentInbox.last_error == code))
        case = await s.scalar(
            select(ReconciliationCase).where(ReconciliationCase.inbox_id == event.id)
        )
        assert case.status == "open"
        losing = one if event.event_id == one.eventId else two
    assert (await retry_payment_inbox(postgres))["attempted"] == 0
    with pytest.raises(APIError) as err:
        await process_payment_inbox(event.id, postgres)
    assert err.value.code == code
    stale = await reconcile(postgres)
    assert stale == [case.detail]
    async with api(postgres) as c:
        path = f"/api/admin/payment-events/{event.id}"
        claim = f"/api/admin/reconciliation-cases/{case.id}/acknowledge"
        body = {
            "channelReference": "channel-evidence",
            "reason": "Provider confirmed another order",
        }

        async def resolve(user):
            return await c.post(path + "/resolve", headers=auth(user), json=body)

        assert (await resolve(a)).status_code == 409
        detail = (await c.get(path + "/resolution", headers=auth(a))).json()
        assert detail["caseId"] == case.id and detail["canClaim"] and not detail["canResolve"]
        assert (await c.post(claim, headers=auth(a))).status_code == 200
        assert (await c.post(claim, headers=auth(b))).status_code == 409
        assert (await resolve(b)).json()["code"] == "CASE_CLAIM_REQUIRED"
        async with postgres.begin() as s:
            assert (await s.get(Order, losing.orderId)).refund_pending == (kind == "refunded")
            await s.execute(update(User).where(User.id == a.id).values(is_active=False))
        assert (await c.post(claim, headers=auth(b))).status_code == 200
        responses = await asyncio.gather(resolve(b), resolve(b))
        assert [r.status_code for r in responses] == [200, 200]
        assert (
            await c.post(
                path + "/resolve", headers=auth(b), json={**body, "reason": "different reason"}
            )
        ).status_code == 409
    await persist_reconciliation(postgres, stale)
    assert (await accept_payment_notice(losing, postgres))["status"] == "already_processed"
    async with postgres() as s:
        assert (await s.get(ReconciliationCase, case.id)).status == "resolved"
        order = await s.get(Order, losing.orderId)
        assert not order.refund_pending
        assert order.payment_status == (
            PaymentStatus.PENDING if kind == "paid" else PaymentStatus.PAID
        )
    assert await reconcile(postgres) == []


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="needs disposable PostgreSQL")
async def test_old_bank_cannot_start_but_can_record_real_outcome():
    async with temporary_database("20261212_finance_scope") as f:
        owner, _, order = await seed(f)
        actor, _ = await admins(f)
        await accept_payment_notice(notice(order), f)
        bank = await save_payout_account(owner.id, "bank", "vault_legacy1234", "sample", f)
        await decide_payout_account(bank.id, actor.id, "verified-0001", f)
        async with f.begin() as s:
            waiting, started = [
                Withdrawal(
                    user_id=owner.id,
                    account_id=bank.id,
                    account_scope="agent",
                    amount=Decimal("10"),
                    idempotency_key="old-order-" + str(i),
                )
                for i in range(2)
            ]
            for w in [waiting, started]:
                s.add(w)
                await s.flush()
                await move_account(s, owner.id, str(w.id), "withdrawal_hold", w.amount)
            started.status = "processing"
            started.claimed_by = started.reviewed_by = actor.id
        async with f.kw["bind"].begin() as con:
            await con.run_sync(upgrade_connection)
        async with api(f) as c:
            path = f"/api/admin/withdrawals/{waiting.id}"
            d = (await c.get(path + "/payout-review-details", headers=auth(actor))).json()
            assert not d["canStart"] and d["canReject"] and not d["canAddEvidence"]
            assert d["canRecordOutcome"] == (d["status"] == "processing")
            assert d["payoutBlocked"] and d["payoutBlockReason"] == "LEGACY_DESTINATION_REVIEW"
            assert (
                await c.post(path + "/review", headers=auth(actor), json={"action": "start"})
            ).status_code == 409
        await review_withdrawal(
            waiting.id, actor.id, "reject", None, f, reason="legacy destination"
        )
        await review_withdrawal(started.id, actor.id, "confirm", "existing-receipt-16", f)
        assert not await reconcile(f)


@pytest.mark.parametrize("disabled", [True, False])
async def test_pause_blocks_new_payout_but_preserves_rejection(postgres, disabled):
    owner, _, order = await seed(postgres)
    actor, _ = await admins(postgres)
    await accept_payment_notice(notice(order), postgres)
    w = await payout(postgres, owner, "5")
    async with postgres.begin() as s:
        if disabled:
            await s.execute(update(User).where(User.id == owner.id).values(is_active=False))
        else:
            s.add(PayoutControl(user_id=owner.id, paused=True))
    with pytest.raises(APIError, match="PAYOUT_SUSPENDED"):
        await review_withdrawal(w.id, actor.id, "start", None, postgres)
    with pytest.raises(APIError, match="PAYOUT_SUSPENDED"):
        await request_withdrawal(
            owner.id, "agent", Decimal("5"), w.account_id, "new-after-pause", postgres
        )
    await review_withdrawal(w.id, actor.id, "reject", None, postgres, reason="paused")
    assert not await reconcile(postgres)


async def test_normal_replacement_after_upgrade_preserves_existing_destination(postgres):
    owner, _, order = await seed(postgres)
    actor, _ = await admins(postgres)
    await accept_payment_notice(notice(order), postgres)

    async def bank(n):
        acct = await save_payout_account(owner.id, "bank", f"vault_current000{n}", "same", postgres)
        return await decide_payout_account(acct.id, actor.id, f"verify-000{n}", postgres)

    old = await bank(1)
    w = await request_withdrawal(owner.id, "agent", Decimal("5"), old.id, "first-request", postgres)
    await bank(2)
    assert (await review_withdrawal(w.id, actor.id, "start", None, postgres)).account_id == old.id


async def test_other_pending_refund_survives_case_closure(postgres):
    actor, _ = await admins(postgres)
    _, _, target = await seed(postgres)
    await accept_payment_notice(notice(target), postgres)
    for _ in range(2):
        _, _, owner = await seed(postgres)
        await accept_payment_notice(notice(owner), postgres)
        original = notice(owner, "refunded")
        await accept_payment_notice(original, postgres)
        with pytest.raises(APIError) as error:
            await accept_payment_notice(
                notice(target, "refunded").model_copy(
                    update={"transactionId": original.transactionId}
                ),
                postgres,
            )
        assert error.value.code == "REFUND_ORDER_CONFLICT"
    async with postgres() as s:
        cases = (await s.scalars(select(ReconciliationCase))).all()
        assert len(cases) == 2
    async with api(postgres) as c:
        for n, case in enumerate(cases):
            assert (
                await c.post(
                    f"/api/admin/reconciliation-cases/{case.id}/acknowledge", headers=auth(actor)
                )
            ).status_code == 200
            assert (
                await c.post(
                    f"/api/admin/payment-events/{case.inbox_id}/resolve",
                    headers=auth(actor),
                    json={
                        "channelReference": f"provider-evidence-{n}",
                        "reason": "Provider confirmed another order",
                    },
                )
            ).status_code == 200
            async with postgres() as s:
                assert (await s.get(Order, target.id)).refund_pending == (n == 0)
    assert not await reconcile(postgres)


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="needs disposable PostgreSQL")
async def test_upgrade_links_legacy_claims_and_only_known_payment_collisions():
    import hashlib

    from sqlalchemy import text

    async with temporary_database("20261215_ledger_guards") as factory:
        actor, _ = await admins(factory)
        _, _, first = await seed(factory)
        _, _, second = await seed(factory)
        await accept_payment_notice(notice(first), factory)
        await accept_payment_notice(notice(first, "refunded"), factory)

        def failed(payload, error):
            return PaymentInbox(
                provider=payload.provider,
                event_id=payload.eventId,
                status="failed",
                payload=payload.model_dump(mode="json"),
                payload_hash="0" * 64,
                last_error=error,
            )

        async with factory.begin() as session:
            payment = failed(
                notice(second).model_copy(update={"transactionId": notice(first).transactionId}),
                "IntegrityError",
            )
            unrelated = failed(notice(second), "IntegrityError")
            refund = failed(
                notice(second, "refunded").model_copy(
                    update={"transactionId": notice(first, "refunded").transactionId}
                ),
                "REFUND_ORDER_CONFLICT",
            )
            session.add_all([payment, unrelated, refund])
            await session.flush()
            detail = f"Order {second.id}: refund conflict on event {refund.id}"
            key = hashlib.sha256(detail.encode()).hexdigest()
            await session.execute(
                text("""INSERT INTO reconciliation_cases(id,detail,status,acknowledged_by)
                VALUES (:key,:detail,'acknowledged',:actor)"""),
                {"key": key, "detail": detail, "actor": actor.id},
            )

        async with factory.kw["bind"].begin() as db:
            await db.run_sync(upgrade_connection)

        async with factory() as session:
            assert (
                await session.get(PaymentInbox, payment.id)
            ).last_error == "PAYMENT_ORDER_CONFLICT"
            assert (await session.get(PaymentInbox, unrelated.id)).last_error == "IntegrityError"
            cases = {c.inbox_id: c for c in await session.scalars(select(ReconciliationCase))}
            assert set(cases) == {payment.id, refund.id}
            assert cases[refund.id].id == key and cases[refund.id].acknowledged_by == actor.id
            assert cases[refund.id].status == "acknowledged" and cases[payment.id].status == "open"
