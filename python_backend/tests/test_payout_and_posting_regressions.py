from datetime import datetime, timezone
from decimal import Decimal

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import select
from test_financial_lifecycle import SETTINGS, accept, account, notice, seed, token

from app import payments
from app.errors import APIError
from app.factory import create_app
from app.models import (
    CommissionLog,
    Order,
    PlatformCommissionLog,
    Refund,
    User,
    UserRole,
    Wallet,
    WalletMovement,
    Withdrawal,
)
from app.payout_accounts import decide_payout_account, save_payout_account
from app.reconciliation import reconcile
from app.routers.finance_accounts import AccountRejectionBody, VerificationBody
from app.routers.finance_withdrawals import ReviewBody
from app.withdrawals import request_withdrawal, review_withdrawal


@pytest.mark.parametrize(
    ("model", "data"),
    [
        (VerificationBody, {"verificationReference": "   \t     "}),
        (AccountRejectionBody, {"reason": "  "}),
        (ReviewBody, {"action": "confirm", "transferReference": "        "}),
        (ReviewBody, {"action": "reject", "rejectionReason": "  ", "failureReference": "        "}),
    ],
)
def test_blank_evidence_is_invalid_at_the_api_boundary(model, data):
    with pytest.raises(ValidationError):
        model(**data)


async def create_admin(factory):
    async with factory.begin() as session:
        admin = User(role=UserRole.ADMIN)
        session.add(admin)
        await session.flush()
        return admin


@pytest.mark.asyncio
async def test_payment_review_ignores_blank_evidence_and_preserves_retry(postgres):
    seller, _, order = await seed(postgres)
    admin = await create_admin(postgres)
    await accept(postgres, notice(order))
    payout = await account(postgres, seller.id)
    item = await request_withdrawal(
        seller.id, "agent", Decimal("10.00"), payout.id, "request-review-payment", postgres
    )
    await review_withdrawal(item.id, admin.id, "start", None, postgres)
    for action, reference, extras in [
        ("confirm", "        ", {}),
        ("reject", None, {"failure_reference": "          ", "reason": "Valid reason"}),
        ("reject", None, {"failure_reference": "valid-failure", "reason": " "}),
    ]:
        with pytest.raises(APIError):
            await review_withdrawal(item.id, admin.id, action, reference, postgres, **extras)
    async with postgres() as session:
        assert (await session.get(Withdrawal, item.id)).status == "processing"
        wallet = await session.scalar(select(Wallet).where(Wallet.user_id == seller.id))
        assert wallet.frozen_balance == Decimal("10.00")
    first = await review_withdrawal(item.id, admin.id, "confirm", "  receipt-test ", postgres)
    second = await review_withdrawal(item.id, admin.id, "confirm", "receipt-test", postgres)
    assert first.payout_reference == second.payout_reference == "receipt-test"
    assert first.version == second.version


@pytest.mark.asyncio
async def test_rejected_account_decisions_are_private_and_separate_from_payout_picker(postgres):
    seller, _, _ = await seed(postgres)
    other, _, _ = await seed(postgres)
    admin = await create_admin(postgres)
    old = await account(postgres, seller.id)
    new = await save_payout_account(seller.id, "bank", "vault_rejected_1234", "Test", postgres)
    with pytest.raises(APIError):
        await decide_payout_account(new.id, admin.id, "   \t    ", postgres)
    await decide_payout_account(new.id, admin.id, None, postgres, rejection=" Provide a new proof ")
    transport = httpx.ASGITransport(app=create_app(SETTINGS, session_factory=postgres))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        path = "/api/agent/payout-accounts"
        own = {"Authorization": "Bearer " + token(seller.id)}
        outsider = {"Authorization": "Bearer " + token(other.id)}
        assert [item["id"] for item in (await client.get(path, headers=own)).json()["items"]] == [
            str(old.id)
        ]
        history = (await client.get(path + "/decisions", headers=own)).json()["items"]
        assert len(history) == 1 and history[0]["decidedAt"]
        assert history[0]["reason"] == "Provide a new proof"
        assert history[0]["accountHint"] == "1234"
        assert (await client.get(path + "/decisions", headers=outsider)).json() == {"items": []}
        result = await client.get("/api/admin/payout-accounts/decisions", headers=own)
        assert result.status_code in (401, 403)
    with pytest.raises(APIError):
        await request_withdrawal(
            seller.id, "agent", Decimal("1.00"), new.id, "rejected-account-test", postgres
        )
    replacement = await save_payout_account(
        seller.id, "bank", "vault_rejected_1234", "New proposal", postgres
    )
    assert replacement.id != new.id and replacement.status == "pending"


@pytest.mark.asyncio
async def test_missing_wallet_is_reported_and_zero_wallet_is_healthy(postgres):
    seller, missing, _ = await seed(postgres, has_parent=True, wallet=False)
    admin = await create_admin(postgres)
    issues = await reconcile(postgres)
    assert issues == [f"Account {missing.id}: agent wallet missing"]
    transport = httpx.ASGITransport(app=create_app(SETTINGS, session_factory=postgres))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        headers = {"Authorization": "Bearer " + token(admin.id, "admin")}
        path = "/api/admin/agents/"
        bad = await client.get(path + str(missing.id), headers=headers)
        assert bad.status_code == 409 and bad.json()["code"] == "WALLET_NOT_FOUND"
        good = await client.get(path + str(seller.id), headers=headers)
        assert good.json()["balance"] == "0.00"


@pytest.mark.asyncio
async def test_posting_time_keeps_credits_and_reversals_in_consistent_utc_periods(
    postgres, monkeypatch
):
    _, _, order = await seed(postgres, has_parent=True)
    settle = datetime(2030, 11, 30, 23, 59, 59, 999999, timezone.utc)
    reverse = datetime(2030, 12, 1, tzinfo=timezone.utc)
    times = iter((settle, reverse))

    async def clock(_session):
        return next(times)

    monkeypatch.setattr(payments, "posting_time", clock)
    await accept(postgres, notice(order))
    await accept(postgres, notice(order, "refunded"))
    async with postgres() as session:
        saved = await session.get(Order, order.id)
        assert saved.paid_at == saved.settled_at == settle
        assert saved.refunded_at == reverse
        assert await session.scalar(select(PlatformCommissionLog.created_at)) == settle
        assert set(await session.scalars(select(CommissionLog.created_at))) == {settle}
        assert await session.scalar(select(Refund.created_at)) == reverse
        moves = (
            await session.execute(
                select(WalletMovement.kind, WalletMovement.created_at).where(
                    WalletMovement.business_id == str(order.id)
                )
            )
        ).all()
        assert len(moves) == 6
        assert set(moves) == {("commission", settle), ("refund", reverse)}
    assert await reconcile(postgres) == []
