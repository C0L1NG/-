import asyncio
import base64
import json
import os
import time
import uuid
from dataclasses import replace
from decimal import Decimal

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select
from test_financial_lifecycle import SETTINGS, seed

from app.factory import create_app
from app.models import Order, PaymentInbox, PaymentStatus, PlatformWallet, Wallet
from app.reconciliation import reconcile

URL = "/api/payments/wechat/notify"


@pytest.fixture()
def channel(tmp_path):
    signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    secret = os.urandom(16).hex()
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            dict(
                app_id="wx_test",
                merchant_id="100123",
                api_v3_key=secret,
                public_key_id="PUB_KEY_ID_100",
                public_key_pem=signer.public_key()
                .public_bytes(
                    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
                )
                .decode(),
            )
        )
    )
    settings = replace(SETTINGS, payment_webhook_secret="", wechat_pay_config_file=str(path))

    def make(order, refund=False, age=0, bad_cipher=False, **kwargs):
        event = {
            "out_trade_no": order.order_no,
            "mchid": "100123",
            "transaction_id": order.id.hex,
            "amount": {"total": 25000, "currency": "CNY"},
        }
        if refund:
            event.update(refund_id="r" + order.id.hex[:30], refund_status="SUCCESS")
            event["amount"] = {"total": 25000, "refund": 25000}
        else:
            event.update(appid="wx_test", trade_state="SUCCESS")
        event.update(kwargs)
        nonce = os.urandom(6).hex()
        kind = "refund" if refund else "transaction"
        data = AESGCM(secret.encode()).encrypt(
            nonce.encode(), json.dumps(event).encode(), kind.encode()
        )
        raw = json.dumps(
            dict(
                id=str(uuid.uuid4()),
                resource_type="encrypt-resource",
                event_type="REFUND.SUCCESS" if refund else "TRANSACTION.SUCCESS",
                resource=dict(
                    algorithm="AEAD_AES_256_GCM",
                    original_type=kind,
                    associated_data=kind,
                    nonce=nonce,
                    ciphertext=base64.b64encode(data[:-1] if bad_cipher else data).decode(),
                ),
            )
        ).encode()
        ts = str(int(time.time()) - age)
        signature = signer.sign(
            f"{ts}\nabc\n".encode() + raw + b"\n", padding.PKCS1v15(), hashes.SHA256()
        )
        headers = {
            "Wechatpay-Timestamp": ts,
            "Wechatpay-Serial": "PUB_KEY_ID_100",
            "Wechatpay-Nonce": "abc",
            "Wechatpay-Signature": base64.b64encode(signature).decode(),
        }
        return dict(content=raw, headers=headers)

    return settings, make


@pytest.mark.asyncio
async def test_verified_wechat_payment_and_refund(postgres, channel):
    settings, make = channel
    seller, parent, order = await seed(postgres, has_parent=True)
    app = create_app(settings, session_factory=postgres)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        signed = make(order)
        responses = await asyncio.gather(*(client.post(URL, **signed) for _ in range(5)))
        assert all(r.status_code == 204 and r.content == b"" for r in responses)
        async with postgres() as db:
            assert (await db.get(PlatformWallet, "platform")).balance == Decimal("30")
            for user, value in [(seller, 49), (parent, 21)]:
                assert (
                    await db.scalar(select(Wallet.balance).where(Wallet.user_id == user.id))
                    == value
                )
        for _ in range(2):
            assert (await client.post(URL, **make(order, True))).status_code == 204
        async with postgres() as db:
            assert (await db.get(Order, order.id)).payment_status == PaymentStatus.REFUNDED
            assert (await db.get(PlatformWallet, "platform")).balance == 0
        assert await reconcile(postgres) == []


@pytest.mark.asyncio
async def test_channel_rejects_invalid_evidence_before_posting(postgres, channel):
    settings, make = channel
    _, _, order = await seed(postgres)
    app = create_app(settings, session_factory=postgres)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        changed = make(order)
        changed["content"] += b" "
        wrong_key = make(order)
        wrong_key["headers"]["Wechatpay-Serial"] = "PUB_KEY_ID_999"
        for data in (changed, wrong_key, make(order, age=370)):
            assert (await client.post(URL, **data)).status_code == 401
        for data in (
            make(order, bad_cipher=True),
            make(order, appid="other"),
            make(order, mchid="other"),
            make(order, trade_state="CLOSED"),
            make(order, amount={"total": True, "currency": "CNY"}),
            make(order, amount={"total": 25000, "currency": "USD"}),
        ):
            assert (await client.post(URL, **data)).status_code == 400
        assert (
            await client.post(URL, **make(order, amount={"total": 123, "currency": "CNY"}))
        ).status_code == 409
        assert (await client.post(URL, **make(order, out_trade_no="unknown"))).status_code == 404
        assert (await client.post(URL, content=b"x" * 16385)).status_code == 413
        async with postgres() as db:
            assert await db.scalar(select(PaymentInbox.id)) is None


@pytest.mark.asyncio
async def test_out_of_order_and_mismatched_refunds(postgres, channel):
    settings, make = channel
    app = create_app(settings, session_factory=postgres)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        _, _, order = await seed(postgres)
        assert (await client.post(URL, **make(order, True))).status_code == 204
        assert (await client.post(URL, **make(order))).status_code == 204
        async with postgres() as db:
            assert (await db.get(Order, order.id)).payment_status == PaymentStatus.REFUNDED
        for fields in (dict(transaction_id="other"), dict(amount={"total": 25000, "refund": 123})):
            _, _, order = await seed(postgres)
            assert (await client.post(URL, **make(order))).status_code == 204
            assert (await client.post(URL, **make(order, True, **fields))).status_code == 409
            async with postgres() as db:
                current = await db.get(Order, order.id)
                assert current.refund_pending and current.payment_status == PaymentStatus.PAID
        _, _, order = await seed(postgres)
        assert (
            await client.post(URL, **make(order, True, transaction_id="other"))
        ).status_code == 204
        assert (await client.post(URL, **make(order))).status_code == 409
        async with postgres() as db:
            assert (await db.get(Order, order.id)).refund_pending


def test_production_config_fails_closed(channel):
    settings, _ = channel
    for config in [
        replace(settings, production=True),
        replace(settings, payment_webhook_secret="s" * 32),
        replace(settings, wechat_pay_config_file="missing.json"),
        replace(
            settings, production=True, bff_context_secret=settings.jwt_secret, secure_cookies=True
        ),
    ]:
        with pytest.raises(ValueError):
            create_app(config, session_factory=lambda: None)
