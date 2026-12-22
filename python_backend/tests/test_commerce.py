import asyncio
import json
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pyotp
import pytest
from sqlalchemy import func, select, update
from test_financial_lifecycle import SETTINGS, FakeWechat, accept, notice, seed, token

from app.bills import CST, compare
from app.checkout import reconcile_order
from app.controls import mfa_keys, risk_check
from app.errors import APIError
from app.factory import create_app
from app.models import TransferJob, User, UserRole, Wallet, Withdrawal
from app.payout_accounts import save_payout_account
from app.reconciliation import reconcile
from app.security import hash_password
from app.transfers import advance_transfer
from app.withdrawals import request_withdrawal, review_withdrawal

pytestmark = pytest.mark.asyncio


def bearer(user, role="agent"):
    return {"Authorization": "Bearer " + token(user.id, role)}


def channel():
    return SimpleNamespace(
        wx=SimpleNamespace(app_id="wx123", merchant_id="999"),
        transfer=dict(scene_id="111", report=[], max_fen=5000),
        call=AsyncMock(),
        cashier=lambda value: {"package": "prepay_id=" + value},
        notify="https://example.com/api/payments/wechat/notify",
    )


def client(app):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"Origin": "http://test"},
    )


async def admins(factory):
    async with factory.begin() as db:
        one = User(
            role=UserRole.ADMIN,
            login_name="alice",
            password_hash=hash_password("long-password-123"),
        )
        two = User(role=UserRole.ADMIN, login_name="bob", wechat_open_id="new-agent-id")
        db.add_all([one, two])
        await db.flush()
        return one, two


async def test_mfa_both_logins_ticket_replay_rotation_and_audit(postgres):
    one, two = await admins(postgres)
    keys = {str(x.id): pyotp.random_base32() for x in (one, two)}
    with pytest.raises(ValueError):
        mfa_keys(json.dumps(dict.fromkeys(keys, keys[str(one.id)])))
    app = create_app(
        replace(SETTINGS, admin_mfa_json=json.dumps(keys)),
        session_factory=postgres,
        admin_wechat=FakeWechat(),
    )
    async with client(app) as c:
        url = "/api/auth/admin/login"
        args = dict(username="alice", password="long-password-123")
        assert (await c.post(url, json=args)).json()["code"] == "ADMIN_OTP_REQUIRED"
        otp = {"X-Admin-OTP": pyotp.TOTP(keys[str(one.id)]).now()}
        response = await c.post(url, json=args, headers=otp)
        auth = {"Authorization": "Bearer " + response.json()["accessToken"]}
        assert (await c.post(url, json=args, headers=otp)).json()["code"] == "ADMIN_OTP_REPLAYED"
        path = "/api/auth/wechat/admin-login"
        assert (await c.post(path, json={"code": "wx-code"})).status_code == 401
        assert (
            await c.post(
                path,
                json={"code": "wx-code"},
                headers={"X-Admin-OTP": pyotp.TOTP(keys[str(two.id)]).now()},
            )
        ).status_code == 200
        assert (
            await c.get("/api/admin/operator-audit", headers=bearer(one, "admin"))
        ).status_code == 401
        logs = (await c.get("/api/admin/operator-audit", headers=auth)).json()["items"]
        assert any(x["code"] == "ADMIN_OTP_REPLAYED" for x in logs)
        assert not any(key in str(logs) for key in keys.values())
        ticket = (await c.post("/api/auth/admin/web-ticket", headers=auth)).json()["ticket"]
        assert (await c.post("/api/auth/web/exchange", json={"ticket": ticket})).status_code == 200
        app.state.mfa[str(one.id)] = pyotp.random_base32()
        assert (await c.get("/api/admin/operator-audit", headers=auth)).status_code == 401


async def test_checkout_bound_customer_and_verified_recovery(postgres):
    seller, parent, o = await seed(postgres, True)
    app = create_app(SETTINGS, session_factory=postgres, wechat=FakeWechat())
    merchant = app.state.merchant = channel()
    merchant.call.return_value = {"prepay_id": "wx-test"}
    async with client(app) as c:
        path = "/api/agent/checkout-links"
        args = {"orderNo": o.order_no}
        assert (await c.post(path, json=args, headers=bearer(parent))).status_code == 404
        ticket = (await c.post(path, json=args, headers=bearer(seller))).json()["ticket"]
        assert (
            await c.get("/api/agent/overview", headers={"Authorization": "Bearer " + ticket})
        ).status_code == 401
        path = "/api/payments/checkout/"
        data = {"ticket": ticket, "code": "wx-code"}
        assert (await c.post(path + "status", json={"ticket": ticket})).json()[
            "status"
        ] == "pending"
        for _ in range(2):
            r = await c.post(path + "prepay", json=data)
            assert r.json() == {"package": "prepay_id=wx-test"}, r.text
        assert merchant.call.await_count == 1
        assert merchant.call.await_args.args[1]["amount"]["total"] == 25000
        for trade, expected in [("USERPAYING", "verifying"), ("NOTPAY", "pending")]:
            merchant.call.return_value = dict(
                appid="wx123", mchid="999", out_trade_no=o.order_no, trade_state=trade
            )
            assert (await c.post(path + "status", json={"ticket": ticket})).json()[
                "status"
            ] == expected
        app.state.wechat = SimpleNamespace(
            code2session=AsyncMock(return_value=SimpleNamespace(open_id="other"))
        )
        assert (await c.post(path + "prepay", json=data)).json()["code"] == "CHECKOUT_ALREADY_BOUND"
        app.state.wechat.code2session.return_value.open_id = seller.wechat_open_id
        assert (await c.post(path + "prepay", json=data)).json()["code"] == "RISK_SELF_ORDER"
        evidence = dict(
            appid="wx123",
            mchid="999",
            out_trade_no=o.order_no,
            trade_state="SUCCESS",
            amount=dict(currency="CNY", total=25000),
            transaction_id="wx12345",
            payer={"openid": "wrong"},
        )
        merchant.call.return_value = evidence
        with pytest.raises(APIError):
            await reconcile_order(postgres, merchant, o.id)
        evidence["payer"]["openid"] = "new-agent-id"
        for _ in range(2):
            assert await reconcile_order(postgres, merchant, o.id) == "SUCCESS"
        assert (await c.post(path + "status", json={"ticket": ticket})).json()["status"] == "paid"
        assert await reconcile(postgres) == []
    async with postgres() as db:
        assert await db.scalar(select(Wallet.balance).where(Wallet.user_id == seller.id)) == 49


@pytest.mark.parametrize("end", ["SUCCESS", "FAIL", "CANCELLED"])
async def test_auto_payout_two_people_transfer_identity_and_timeout(postgres, end, monkeypatch):
    monkeypatch.setattr("app.transfers.gate.permitted", AsyncMock(return_value=True))
    seller, parent, o = await seed(postgres, True)
    one, two = await admins(postgres)
    await accept(postgres, notice(o))
    dest = await save_payout_account(seller.id, "wechat", None, None, postgres)
    w = await request_withdrawal(
        seller.id, "agent", Decimal("5.00"), dest.id, "withdrawal-test-01", postgres
    )
    app = create_app(replace(SETTINGS, dual_review=True), session_factory=postgres)
    m = app.state.merchant = channel()
    path = "/api/admin/withdrawals/" + str(w.id)
    async with client(app) as c:
        body = {"expectedVersion": w.version}
        first = bearer(one, "admin")
        second = bearer(two, "admin")
        details = path + "/payout-review-details"
        pending = (await c.get(details, headers=first)).json()
        assert pending["canApprove"] and not pending["canStart"] and pending["automatic"]
        assert (
            await c.post(path + "/approve", headers=bearer(seller), json=body)
        ).status_code == 401
        assert (await c.post(path + "/approve", headers=first, json=body)).status_code == 200
        assert not (await c.get(details, headers=first)).json()["canStart"]
        assert (await c.get(details, headers=second)).json()["canStart"]
        review = {**body, "action": "start"}
        assert (await c.post(path + "/review", headers=first, json=review)).json()[
            "code"
        ] == "SECOND_REVIEWER_REQUIRED"
        assert (await c.post(path + "/review", headers=second, json=review)).json()[
            "code"
        ] == "PAYOUT_MODE_CHANGED"
        r = await c.post(
            path + "/review", headers={**second, "X-Confirm-Automatic": "yes"}, json=review
        )
        assert r.status_code == 200, r.text
        processing = (await c.get(details, headers=second)).json()
        assert processing["transferState"] == "queued"
        assert not processing["canRecordOutcome"] and not processing["canReject"]
        with pytest.raises(APIError):
            await review_withdrawal(w.id, two.id, "confirm", "fakebill123", postgres)

        async def due():
            async with postgres.begin() as db:
                await db.execute(update(TransferJob).values(next_check=func.now()))

        result = dict(
            out_bill_no=w.id.hex,
            transfer_bill_no="wechat-bill-123",
            mch_id="999",
            appid="wx123",
            openid=seller.wechat_open_id,
            transfer_amount=500,
            state="WAIT_USER_CONFIRM",
            package_info="package",
        )
        m.call.side_effect = [
            httpx.ReadTimeout("timeout") if end == "SUCCESS" else result,
            result,
            {**result, "state": end, "transfer_amount": 100},
            {**result, "state": end},
        ]
        if end == "SUCCESS":
            with pytest.raises(httpx.ReadTimeout):
                await advance_transfer(postgres, m)
        else:
            await advance_transfer(postgres, m)
        await due()
        await advance_transfer(postgres, m)
        endpoint = f"/api/agent/withdrawals/{w.id}/transfer"
        assert (await c.get(endpoint, headers=bearer(parent))).status_code == 404
        assert (await c.get(endpoint, headers=bearer(seller))).json()["package"] == "package"
        await due()
        with pytest.raises(APIError):
            await advance_transfer(postgres, m)
        async with postgres() as db:
            assert (await db.get(Withdrawal, w.id)).status == "processing"
            assert (
                await db.scalar(select(Wallet.frozen_balance).where(Wallet.user_id == seller.id))
                == 5
            )
        await due()
        await advance_transfer(postgres, m)
        assert not await advance_transfer(postgres, m)
        assert sum(len(call.args) == 2 for call in m.call.await_args_list) == 1
        async with postgres() as db:
            assert (await db.get(Withdrawal, w.id)).status == (
                "paid" if end == "SUCCESS" else "rejected"
            )
            assert await db.scalar(select(Wallet.balance).where(Wallet.user_id == seller.id)) == (
                44 if end == "SUCCESS" else 49
            )
        assert await reconcile(postgres) == []


async def test_risk_serializes_new_orders_without_blocking_replays(postgres):
    one, _ = await admins(postgres)
    seller, _, _ = await seed(postgres)
    app = create_app(replace(SETTINGS, dual_review=True), session_factory=postgres)
    async with client(app) as c:

        async def order(i):
            return await c.post(
                "/api/admin/orders",
                headers=bearer(one, "admin"),
                json=dict(
                    orderNo=f"order-{i}",
                    customerId="same",
                    promoterId=str(seller.id),
                    totalAmount="10.00",
                    profitAmount="1.00",
                ),
            )

        results = await asyncio.gather(*(order(i) for i in range(7)))
        assert sum(r.status_code == 201 for r in results) == 5, [r.text for r in results]
        assert sum(r.status_code == 429 for r in results) == 2
        assert (
            await order(next(i for i, r in enumerate(results) if r.status_code == 201))
        ).status_code == 201
        logs = await c.get("/api/admin/operator-audit?riskOnly=true", headers=bearer(one, "admin"))
        assert len(logs.json()["items"]) == 2
    async with postgres.begin() as db:
        with pytest.raises(APIError):
            await risk_check(db, seller.id, amount=Decimal("50000.01"))


async def test_statement_discrepancies_never_post_money(postgres):
    m = channel()
    day = datetime.now(CST).date() - timedelta(days=1)
    header = "公众账号ID,商户号,货币种类,交易状态,商户订单号,微信订单号,订单金额"
    row = "`wx123,`999,`CNY,`SUCCESS,`ORD,`TX,`100.00"
    m.statement = AsyncMock(return_value=f"{header}\n{row}\n总交易单数\n`1\n".encode())
    report = await compare(postgres, m, day)
    assert report["differenceCount"] == 1
    assert report["items"][0]["reason"] == "CHANNEL_ONLY"
    assert await reconcile(postgres) == []
    m.statement.return_value = m.statement.return_value.replace(b"999", b"888")
    with pytest.raises(APIError):
        await compare(postgres, m, day)


async def test_transport_verifies_real_headers_and_signed_file_checksum():
    import base64
    import hashlib
    import time

    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    from app.merchant import Merchant
    from app.wechat_pay import WechatPay

    signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    merchant_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    cfg = dict(
        merchant_serial="AF01",
        merchant_private_key_pem=merchant_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode(),
        notify_url="https://example.com/api/payments/wechat/notify",
    )
    wx = WechatPay("wx123", "999", "PUB_KEY_ID_TEST", signer.public_key(), None)
    raw = b"test-data"
    meta = dict(
        hash_type="SHA1",
        hash_value=hashlib.sha1(raw, usedforsecurity=False).hexdigest(),
        download_url="https://api.mch.weixin.qq.com/v3/billdownload/file?token=test",
    )

    def respond(request):
        assert request.url.host == "api.mch.weixin.qq.com"
        auth = request.headers["Authorization"]
        assert auth.startswith("WECHATPAY2-SHA256-RSA2048 ")
        fields = dict(
            pair.split("=", 1) for pair in auth.split(" ", 1)[1].replace('"', "").split(",")
        )
        canonical = "\n".join(
            (
                request.method,
                request.url.raw_path.decode(),
                fields["timestamp"],
                fields["nonce_str"],
                request.content.decode(),
                "",
            )
        )
        merchant_key.public_key().verify(
            base64.b64decode(fields["signature"]),
            canonical.encode(),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
        if request.url.path.endswith("/file"):
            return httpx.Response(200, content=raw)
        body = json.dumps(meta).encode()
        ts = str(int(time.time()))
        sig = signer.sign(
            f"{ts}\nnonce\n".encode() + body + b"\n", padding.PKCS1v15(), hashes.SHA256()
        )
        return httpx.Response(
            200,
            content=body if request.method == "GET" else b"{}",
            headers={
                "Wechatpay-Serial": wx.key_id,
                "Wechatpay-Nonce": "nonce",
                "Wechatpay-Timestamp": ts,
                "Wechatpay-Signature": base64.b64encode(sig).decode(),
            },
        )

    m = Merchant(wx, cfg, httpx.MockTransport(respond))
    async with m.client:
        with pytest.raises(APIError, match="UNVERIFIED_CHANNEL_RESULT"):
            await m.call("/v3/pay/transactions/jsapi", {"description": "订单"})
        day = datetime.now(CST).date()
        assert await m.statement(day) == raw
        raw = b"wrong"
        with pytest.raises(APIError, match="BILL_CHECKSUM_MISMATCH"):
            await m.statement(day)
        meta["download_url"] = "https://other.example.com/v3/billdownload/file?token=test"
        with pytest.raises(APIError, match="INVALID_BILL_METADATA"):
            await m.statement(day)


async def test_refund_rate_stops_new_sales_and_withdrawals_not_settlement(postgres):
    from app.models import Order

    seller, _, original = await seed(postgres)
    async with postgres.begin() as db:
        orders = [
            Order(
                order_no=f"velocity-{i}",
                customer_id=f"cust-{i}",
                promoter_id=seller.id,
                total_amount=Decimal("250.00"),
                profit_amount=Decimal("100.00"),
            )
            for i in range(10)
        ]
        db.add_all(orders)
    for order in orders:
        await accept(postgres, notice(order))
    for order in orders[:5]:
        await accept(postgres, notice(order, "refunded"))
    async with postgres.begin() as db:
        for kwargs in (dict(customer="new"), dict(amount=Decimal("1.00"))):
            with pytest.raises(APIError, match="RISK_REFUND_RATE"):
                await risk_check(db, seller.id, **kwargs)
    assert (await accept(postgres, notice(original)))["status"] == "settled"
    assert await reconcile(postgres) == []


async def test_only_one_reviewer_wins_and_pause_prevents_dispatch(postgres):
    from app.models import PayoutControl

    seller, _, order = await seed(postgres)
    one, two = await admins(postgres)
    await accept(postgres, notice(order))
    dest = await save_payout_account(seller.id, "wechat", None, None, postgres)
    w = await request_withdrawal(
        seller.id, "agent", Decimal("5.00"), dest.id, "concurrent-review", postgres
    )

    async def approve(admin):
        return await review_withdrawal(
            w.id, admin.id, "approve", None, postgres, protected=True, expected_version=w.version
        )

    approvals = await asyncio.gather(approve(one), approve(two), return_exceptions=True)
    assert sum(isinstance(row, Withdrawal) for row in approvals) == 1
    second = two if isinstance(approvals[0], Withdrawal) else one
    m = channel()
    await review_withdrawal(
        w.id,
        second.id,
        "start",
        None,
        postgres,
        protected=True,
        merchant=m,
        confirm_automatic=True,
        expected_version=w.version,
    )
    async with postgres.begin() as db:
        db.add(PayoutControl(user_id=seller.id, paused=True))
    await asyncio.gather(advance_transfer(postgres, m), advance_transfer(postgres, m))
    m.call.assert_not_awaited()
    async with postgres() as db:
        assert (await db.get(TransferJob, w.id)).state == "blocked"
        assert (
            await db.scalar(select(Wallet.frozen_balance).where(Wallet.user_id == seller.id)) == 5
        )
    assert await reconcile(postgres) == []
