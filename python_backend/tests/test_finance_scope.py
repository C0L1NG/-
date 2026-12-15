"""Scope migration, changes of role, receipt evidence and durable handovers."""

import asyncio
import os
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError
from test_financial_lifecycle import SETTINGS, notice, seed, token
from test_second_review_regressions import admins, payout

from app.factory import create_app
from app.migrations import upgrade_connection
from app.models import (
    Order,
    PayoutAccount,
    ReconciliationClaim,
    User,
    UserRole,
    Wallet,
    WalletMovement,
    Withdrawal,
)
from app.operations import persist_reconciliation
from app.payments import accept_payment_notice
from app.reconciliation import reconcile
from app.withdrawals import request_withdrawal, review_withdrawal
from tools.test_database import temporary_database

pytestmark = pytest.mark.asyncio


def auth(user, role="admin", version=0):
    return {"Authorization": "Bearer " + token(user.id, role, version)}


def api(factory):
    app = create_app(SETTINGS, session_factory=factory)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="needs disposable PostgreSQL")
async def test_migration_preserves_history_and_retires_ambiguous_destinations():
    async with temporary_database("20261209_withdrawal_handoff") as factory:
        owner, _ = await admins(factory)
        async with factory.kw["bind"].begin() as conn:
            for name, scopes in [
                ("single", ["agent"]),
                ("mixed", ["platform", "agent"]),
                ("unknown", []),
            ]:
                account = await conn.scalar(
                    text("""
                    INSERT INTO payout_accounts(user_id,provider,account_reference,label,verified,status)
                    VALUES(:owner,'bank',:label,:label,true,:status) RETURNING id
                """),
                    dict(
                        owner=owner.id,
                        label=name,
                        status="retired" if name != "mixed" else "active",
                    ),
                )
                for scope in scopes:
                    await conn.execute(
                        text("""
                        INSERT INTO withdrawals(user_id,account_id,account_scope,amount,idempotency_key)
                        VALUES (:owner,:account,:scope,1,:key)
                    """),
                        dict(owner=owner.id, account=account, scope=scope, key=name + scope),
                    )
        async with factory.kw["bind"].begin() as conn:
            await conn.run_sync(upgrade_connection)
            rows = (
                await conn.execute(
                    text("SELECT label,account_scope,status FROM payout_accounts ORDER BY label")
                )
            ).all()
            assert rows == [
                ("mixed", "unassigned", "retired"),
                ("single", "agent", "retired"),
                ("unknown", "unassigned", "retired"),
            ]
            assert await conn.scalar(text("SELECT count(*) FROM withdrawals")) == 3
        with pytest.raises(DBAPIError, match="not verified for this scope"):
            async with factory.begin() as session:
                await session.execute(
                    text("""
                    INSERT INTO withdrawals(user_id,account_id,account_scope,amount,idempotency_key)
                    SELECT user_id,id,'agent',1,'reused-bank' FROM payout_accounts WHERE label='mixed'
                """)
                )
        with pytest.raises(DBAPIError, match="immutable"):
            async with factory.begin() as session:
                await session.execute(update(PayoutAccount).values(account_scope="platform"))


async def test_role_change_requires_fresh_verification_and_separates_all_pages(postgres):
    _, _, order = await seed(postgres)
    await accept_payment_notice(notice(order), postgres)
    owner, reviewer = await admins(postgres)
    merchant = "/api/admin/payout-accounts"
    agent = "/api/agent"
    bank = {"provider": "bank", "vaultReference": "vault_merchant0001", "label": "Bank"}
    async with api(postgres) as client:

        async def verify(account):
            return await client.post(
                f"{merchant}/{account}/verify",
                headers=auth(reviewer),
                json={"verificationReference": "check-" + account},
            )

        old = (await client.post(merchant, headers=auth(owner), json=bank)).json()["id"]
        assert (await verify(old)).status_code == 200
        pending = (
            await client.post(
                merchant, headers=auth(owner), json={**bank, "vaultReference": "vault_merchant0002"}
            )
        ).json()["id"]
        prior = await request_withdrawal(
            owner.id, "platform", Decimal("1.00"), old, "merchant-0001", postgres
        )
        await review_withdrawal(prior.id, reviewer.id, "start", None, postgres)
        async with postgres.begin() as session:
            await session.execute(
                update(User)
                .where(User.id == owner.id)
                .values(role=UserRole.AGENT, referral_code="REVIEW1212", token_version=1)
            )
            session.add(Wallet(user_id=owner.id))
            own = Order(
                order_no="own-1212",
                customer_id="test",
                promoter_id=owner.id,
                total_amount=Decimal("250"),
                profit_amount=Decimal("100"),
            )
            session.add(own)
            await session.flush()
        await accept_payment_notice(notice(own), postgres)
        headers = auth(owner, "agent", 1)
        assert (await verify(pending)).status_code == 409
        assert (await client.get(merchant + "/pending", headers=auth(reviewer))).json()[
            "total"
        ] == 0
        assert not (await client.get(agent + "/payout-accounts", headers=headers)).json()["items"]
        assert (await client.get(agent + "/withdrawals", headers=headers)).json()["total"] == 0
        assert (
            await client.get(agent + "/withdrawal-intents?key=merchant-0001", headers=headers)
        ).status_code == 404
        async with postgres() as session:
            count = await session.scalar(select(func.count()).select_from(WalletMovement))
        body = {"accountId": old, "amount": "3.00", "idempotencyKey": "new-request-0001"}
        denied = await client.post(agent + "/withdrawals", headers=headers, json=body)
        assert (
            denied.status_code == 409
            and denied.json()["code"] == "VERIFIED_PAYOUT_ACCOUNT_REQUIRED"
        )
        async with postgres() as session:
            assert (
                await session.scalar(
                    select(Wallet.frozen_balance).where(Wallet.user_id == owner.id)
                )
                == 0
            )
            assert await session.scalar(select(func.count()).select_from(WalletMovement)) == count
        fresh = (await client.post(agent + "/payout-accounts", headers=headers, json=bank)).json()
        assert fresh["id"] != old and not fresh["verified"]
        assert (await verify(fresh["id"])).status_code == 200
        for n in (1, 2):
            body.update(accountId=fresh["id"], idempotencyKey=f"new-request-000{n}")
            assert (
                await client.post(agent + "/withdrawals", headers=headers, json=body)
            ).status_code == 201
        for page in (1, 2, 3):
            result = (
                await client.get(agent + f"/withdrawals?page={page}&pageSize=1", headers=headers)
            ).json()
            assert result["total"] == 2 and len(result["items"]) == int(page < 3)
            assert all(item["accountScope"] == "agent" for item in result["items"])
        await review_withdrawal(prior.id, reviewer.id, "confirm", "merchant-paid-001", postgres)
        assert not await reconcile(postgres)


@pytest.mark.parametrize(
    "field",
    ["payout_reference", "failure_reference", "claimed_by", "reviewed_by", "rejection_reason"],
)
async def test_reconcile_detects_receipt_or_actor_drift(postgres, field):
    seller, _, order = await seed(postgres)
    await accept_payment_notice(notice(order), postgres)
    actor, other = await admins(postgres)
    item = await payout(postgres, seller, "1.00")
    await review_withdrawal(item.id, actor.id, "start", None, postgres)
    action = "reject" if field in {"failure_reference", "rejection_reason"} else "confirm"
    await review_withdrawal(item.id, actor.id, action, "channel-0001", postgres)
    assert not await reconcile(postgres)
    async with postgres.begin() as session:
        await session.execute(
            update(Withdrawal)
            .where(Withdrawal.id == item.id)
            .values({field: other.id if field.endswith("_by") else "different-0001"})
        )
    issues = await reconcile(postgres)
    assert any(str(item.id) in issue and "history" in issue for issue in issues)
    async with api(postgres) as client:
        details = (
            await client.get(
                f"/api/admin/withdrawals/{item.id}/payout-review-details", headers=auth(actor)
            )
        ).json()
        assert details["historyMismatch"] and not details["legacyRecord"]
        assert details["history"][-1]["reference"] == "channel-0001"


@pytest.mark.parametrize("status", ["paid", "rejected", "processing"])
async def test_version_zero_details_preserve_original_evidence(postgres, status):
    seller, _, order = await seed(postgres)
    await accept_payment_notice(notice(order), postgres)
    actor, _ = await admins(postgres)
    item = await payout(postgres, seller, "1.00")
    async with postgres.begin() as session:
        await session.execute(
            update(Withdrawal)
            .where(Withdrawal.id == item.id)
            .values(
                status=status,
                claimed_by=actor.id,
                reviewed_by=actor.id,
                payout_reference="legacy-paid" if status == "paid" else None,
                rejection_reason="legacy-reason" if status == "rejected" else None,
                failure_reference="legacy-failure" if status == "rejected" else None,
            )
        )
        # Reproduce the migration's read-only marker for a pre-audit row.
        await session.execute(
            text("INSERT INTO legacy_withdrawals VALUES (:id,:status)"),
            dict(id=item.id, status=status),
        )
    async with api(postgres) as client:
        details = (
            await client.get(
                f"/api/admin/withdrawals/{item.id}/payout-review-details", headers=auth(actor)
            )
        ).json()
        assert (
            details["legacyRecord"] and not details["historyMismatch"] and details["history"] == []
        )
        if status == "paid":
            assert details["payoutReference"] == "legacy-paid"
        elif status == "rejected":
            assert (
                details["failureReference"] == "legacy-failure"
                and details["rejectionReason"] == "legacy-reason"
            )
        else:
            await review_withdrawal(item.id, actor.id, "confirm", "legacy-confirm", postgres)
            assert not await reconcile(postgres)


@pytest.mark.parametrize(
    "change", [{"is_active": False}, {"role": UserRole.AGENT, "referral_code": "DOWNGRADED"}]
)
async def test_only_one_successor_claims_orphaned_case(postgres, change):
    original, second = await admins(postgres)
    third, _ = await admins(postgres)
    await persist_reconciliation(postgres, ["test issue"])
    async with api(postgres) as client:
        path = "/api/admin/reconciliation-cases"

        async def case():
            return (await client.get(path, headers=auth(second))).json()["items"][0]

        endpoint = path + "/" + (await case())["id"] + "/acknowledge"

        async def claim(admin):
            return await client.post(endpoint, headers=auth(admin))

        assert (await claim(original)).status_code == 200
        assert (await claim(second)).status_code == 409
        async with postgres.begin() as session:
            await session.execute(update(User).where(User.id == original.id).values(**change))
        assert (await case())["canTakeOver"]
        responses = await asyncio.gather(claim(second), claim(third))
        assert sorted(r.status_code for r in responses) == [200, 409]
        successor = second if responses[0].status_code == 200 else third
        assert (await claim(successor)).status_code == 200
        assert not (await case())["canTakeOver"]
        async with postgres() as session:
            logs = (
                await session.execute(
                    select(
                        ReconciliationClaim.previous_owner_id, ReconciliationClaim.actor_id
                    ).order_by(ReconciliationClaim.created_at)
                )
            ).all()
            assert logs == [(None, original.id), (original.id, successor.id)]
        await persist_reconciliation(postgres, [])
        assert (await claim(successor)).status_code == 409


async def test_discontinuous_handoff_is_rejected_even_if_final_status_matches():
    from types import SimpleNamespace

    from app.withdrawals import withdrawal_history_matches

    first = SimpleNamespace(
        version=1,
        action="start",
        from_status="pending",
        to_status="processing",
        actor_id="first",
        previous_claimant_id=None,
    )
    second = SimpleNamespace(
        version=2,
        action="takeover",
        from_status="processing",
        to_status="processing",
        actor_id="second",
        previous_claimant_id="first",
        reference="case-inquiry",
        reason="handoff",
    )
    item = SimpleNamespace(
        version=2,
        status="processing",
        claimed_by="second",
        reviewed_by="second",
        payout_reference=None,
        failure_reference=None,
        rejection_reason=None,
    )
    assert withdrawal_history_matches(item, [first, second])
    second.previous_claimant_id = "someone-else"
    assert not withdrawal_history_matches(item, [first, second])
    second.previous_claimant_id = "first"
    second.version = 3
    assert not withdrawal_history_matches(item, [first, second])
