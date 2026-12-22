import json
import uuid
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock

import pyotp
import pytest
from sqlalchemy import text, update
from test_commerce import admins, bearer, channel, client
from test_financial_lifecycle import SETTINGS, accept, notice, seed

from app.bills import CST, compare, read_report
from app.checkout import prepare
from app.domains.transfer import gate
from app.domains.transfer.reapproval import replace_approval
from app.errors import APIError
from app.factory import create_app
from app.launch import check_operators
from app.models import CheckoutIntent, TransferJob, User, UserRole
from app.payout_accounts import save_payout_account
from app.reconciliation import reconcile
from app.security import Identity
from app.transfers import advance_transfer
from app.withdrawals import request_withdrawal, review_withdrawal

pytestmark = pytest.mark.asyncio


def identity(user):
    return Identity(user.id, UserRole.ADMIN, user.token_version)


async def queued(db, m):
    seller, _, order = await seed(db, True)
    first, second = await admins(db)
    await accept(db, notice(order))
    dest = await save_payout_account(seller.id, "wechat", None, None, db)
    w = await request_withdrawal(
        seller.id, "agent", Decimal("5.00"), dest.id, "release-review-001", db
    )
    await review_withdrawal(w.id, first.id, "approve", None, db, protected=True, expected_version=0)
    await review_withdrawal(
        w.id,
        second.id,
        "start",
        None,
        db,
        protected=True,
        expected_version=0,
        merchant=m,
        confirm_automatic=bool(m),
    )
    return w, first, second


async def due(db):
    async with db.begin() as s:
        await s.execute(text("UPDATE transfer_jobs SET next_check=now()"))


async def test_gate_pauses_dispatch_not_queries(postgres, tmp_path):
    m = channel()
    m.config_path = tmp_path / "merchant"
    m.config_path.write_bytes(b"tenant")
    m.fingerprint = gate.digest(b"tenant")
    await gate.reset(postgres, m.fingerprint)
    w, first, second = await queued(postgres, m)
    await advance_transfer(postgres, m)
    m.call.assert_not_awaited()
    async with postgres.begin() as s:
        epoch = await s.scalar(
            text(
                "UPDATE payout_gate SET heartbeat=now(),revision='test',snapshot='snap' RETURNING epoch"
            )
        )
    assert not (await gate.control(postgres, identity(first), "approve", epoch))["enabled"]
    with pytest.raises(APIError, match="SECOND_REVIEWER"):
        await gate.control(postgres, identity(first), "approve", epoch)
    assert (await gate.control(postgres, identity(second), "approve", epoch))["enabled"]
    m.config_path.write_bytes(b"rotated")
    await due(postgres)
    await advance_transfer(postgres, m)
    m.call.assert_not_awaited()
    m.config_path.write_bytes(b"tenant")
    m.call.return_value = dict(
        out_bill_no=w.id.hex,
        transfer_bill_no="transfer-123",
        state="WAIT_USER_CONFIRM",
        package_info="abc",
    )
    await due(postgres)
    await advance_transfer(postgres, m)
    assert m.call.await_count == 1
    await gate.control(postgres, identity(first), "pause", epoch)
    m.transfer = None
    m.call.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        await advance_transfer(postgres, m)
    assert "out-bill-no" in m.call.await_args.args[0]
    with pytest.raises(APIError):
        await replace_approval(postgres, identity(first), w.id, 1, "no retry", m)


async def test_inactive_approval_requires_fresh_pair(postgres):
    m = channel()
    w, first, second = await queued(postgres, m)
    async with postgres.begin() as s:
        third = User(role=UserRole.ADMIN, login_name="third")
        s.add(third)
        for value in [False, True]:
            await s.execute(update(User).where(User.id == first.id).values(is_active=value))
    await advance_transfer(postgres, m)
    m.call.assert_not_awaited()
    async with postgres() as s:
        assert (await s.get(TransferJob, w.id)).block_reason == "REAPPROVAL_REQUIRED"
    for who, done in [(first, False), (third, True)]:
        assert (await replace_approval(postgres, identity(who), w.id, 1, "verified unsent", m))[
            "completed"
        ] == done
    assert not await reconcile(postgres)
    async with postgres.begin() as s:
        await s.execute(update(TransferJob).values(state="success"))
    assert any("transfer evidence" in error for error in await reconcile(postgres))


async def test_manual_stays_manual_after_rotation(postgres):
    w, _, second = await queued(postgres, None)
    app = create_app(replace(SETTINGS, dual_review=True), session_factory=postgres)
    app.state.merchant = channel()
    async with client(app) as c:
        body = (
            await c.get(
                f"/api/admin/withdrawals/{w.id}/payout-review-details",
                headers=bearer(second, "admin"),
            )
        ).json()
        assert not body["automatic"] and body["canRecordOutcome"]


@pytest.mark.parametrize("status", ["CLOSED", "PAYERROR", "REVOKED", "REVIEW", "USERPAYING"])
async def test_checkout_terminal(postgres, status):
    _, _, order = await seed(postgres, True)
    m = channel()
    m.call.return_value = {"prepay_id": "wx-test"}
    await prepare(postgres, m, order.id, "buyer")
    async with postgres.begin() as s:
        await s.execute(update(CheckoutIntent).values(channel_state=status))
    with pytest.raises(APIError):
        await prepare(postgres, m, order.id, "buyer")
    assert m.call.await_count == 1


async def test_unusable_operator(postgres):
    first, second = await admins(postgres)
    async with postgres.begin() as s:
        third = User(role=UserRole.ADMIN, password_hash=first.password_hash)
        s.add(third)
        await s.flush()
        keys = {str(u.id): pyotp.random_base32() for u in (first, second, third)}
        settings = replace(
            SETTINGS,
            admin_wechat_app_id="wx",
            admin_wechat_app_secret="secret",
            admin_mfa_json=json.dumps(keys),
        )
        with pytest.raises(ValueError, match="admin_login_method"):
            await check_operators(s, settings)
        third.login_name = "valid"
        await check_operators(s, settings)


async def test_paged_bill_and_independent_review(postgres):
    first, second = await admins(postgres)
    m = channel()
    day = datetime.now(CST).date() - timedelta(days=1)
    header = "公众账号ID,商户号,货币种类,交易状态,商户订单号,微信订单号,订单金额"
    rows = [f"wx123,999,CNY,SUCCESS,ORD{i},TX{i},1.00" for i in range(101)]
    m.statement = AsyncMock(return_value="\n".join([header, *rows, "总交易单数", "101"]).encode())
    data = await compare(postgres, m, day)
    assert len(data["items"]) == 100
    report = uuid.UUID(data["reportId"])
    await read_report(postgres, m, report, 2, identity(first), 100, "claim", "assigned")
    with pytest.raises(APIError):
        await read_report(postgres, m, report, 2, identity(first), 100, "verify", "checked")
    final = await read_report(postgres, m, report, 2, identity(second), 100, "verify", "checked")
    assert final["items"][0]["verify"] == "checked"


async def test_verified_cross_midnight_channel_day(postgres):
    from app.payments import ChannelNotice, accept_payment_notice

    _, _, order = await seed(postgres)
    day = datetime.now(CST).date() - timedelta(days=1)
    await accept_payment_notice(
        ChannelNotice(
            provider="wechatpay",
            transactionId="TX",
            orderId=order.id,
            type="paid",
            eventId="notice",
            amount=order.total_amount,
            occurredAt=datetime.combine(day, datetime.min.time(), CST)
            + timedelta(hours=23, minutes=59),
        ),
        postgres,
    )
    m = channel()
    header = "公众账号ID,商户号,货币种类,交易状态,商户订单号,微信订单号,订单金额"
    row = f"wx123,999,CNY,SUCCESS,{order.order_no},TX,{order.total_amount}"
    m.statement = AsyncMock(return_value=f"{header}\n{row}\n总交易单数\n1\n".encode())
    result = await compare(postgres, m, day)
    assert result["localCount"] == 1 and result["differenceCount"] == 0


async def test_late_prepay_cannot_reopen_closed_intent(postgres):
    _, _, order = await seed(postgres)
    m = channel()

    async def close(*args):
        async with postgres.begin() as s:
            await s.execute(update(CheckoutIntent).values(channel_state="CLOSED"))
        return {"prepay_id": "late"}

    m.call.side_effect = close
    with pytest.raises(APIError, match="ORDER_NOT_PAYABLE"):
        await prepare(postgres, m, order.id, "buyer")
