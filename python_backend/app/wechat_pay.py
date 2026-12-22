"""WeChat Pay API v3, direct merchant, pinned WeChat Pay public key mode."""

import base64
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select

from .errors import APIError
from .models import CheckoutIntent, Order
from .payments import ChannelNotice, accept_payment_notice


def identifier(value, limit=32):
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[a-zA-Z0-9_*-]+", value)
        or len(value) > limit
    ):
        raise ValueError("Invalid identifier")
    return value


def cents(value):
    if type(value) is not int or not 0 < value < 10**18:
        raise ValueError("Invalid amount")
    return Decimal(value).scaleb(-2)


@dataclass(frozen=True)
class WechatPay:
    app_id: str
    merchant_id: str
    key_id: str
    public_key: rsa.RSAPublicKey
    cipher: AESGCM = field(repr=False)

    @classmethod
    def load(cls, path):
        try:
            config = path if isinstance(path, dict) else json.loads(Path(path).read_bytes())
            key = serialization.load_pem_public_key(config["public_key_pem"].encode())
            secret = config["api_v3_key"].encode("ascii")
            if (
                not isinstance(key, rsa.RSAPublicKey)
                or key.key_size != 2048
                or not re.fullmatch(r"PUB_KEY_ID_[0-9]+", config["public_key_id"])
                or len(secret) != 32
            ):
                raise ValueError
            return cls(
                identifier(config["app_id"]),
                identifier(config["merchant_id"]),
                config["public_key_id"],
                key,
                AESGCM(secret),
            )
        except (KeyError, ValueError, TypeError, AttributeError, OSError):
            raise ValueError("Invalid WeChat Pay configuration") from None

    def verify(self, headers, raw):
        def single(name):
            (value,) = headers.getlist("wechatpay-" + name)
            return value

        try:
            timestamp = single("timestamp")
            nonce = single("nonce")
            if (
                single("serial") != self.key_id
                or not re.fullmatch("[0-9]{10}", timestamp)
                or abs(time.time() - int(timestamp)) > 300
                or not 1 <= len(nonce) <= 64
                or headers.getlist("wechatpay-signature-type")
                not in ([], ["WECHATPAY2-SHA256-RSA2048"])
            ):
                raise ValueError
            message = f"{timestamp}\n{nonce}\n".encode("ascii") + raw + b"\n"
            self.public_key.verify(
                base64.b64decode(single("signature"), validate=True),
                message,
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
        except (ValueError, InvalidSignature):
            raise APIError(401, "INVALID_WECHAT_SIGNATURE") from None

    def decode(self, headers, raw):
        self.verify(headers, raw)
        try:
            body = json.loads(raw)
            resource = body["resource"]
            event = body["event_type"]
            paid = event == "TRANSACTION.SUCCESS"
            if (
                event not in ("TRANSACTION.SUCCESS", "REFUND.SUCCESS")
                or body["resource_type"] != "encrypt-resource"
                or resource["algorithm"] != "AEAD_AES_256_GCM"
                or resource["original_type"] != ("transaction" if paid else "refund")
            ):
                raise ValueError
            data = json.loads(
                self.cipher.decrypt(
                    resource["nonce"].encode(),
                    base64.b64decode(resource["ciphertext"], validate=True),
                    resource.get("associated_data", "").encode(),
                )
            )
            if data["mchid"] != self.merchant_id or data.get("appid", self.app_id) != self.app_id:
                raise ValueError
            amount = data["amount"]
            total = cents(amount["total"])
            transaction = identifier(data["transaction_id"])
            if paid:
                if (
                    data["appid"] != self.app_id
                    or data["trade_state"] != "SUCCESS"
                    or amount["currency"] != "CNY"
                ):
                    raise ValueError
            elif data["refund_status"] != "SUCCESS" or amount.get("currency", "CNY") != "CNY":
                raise ValueError
            return (
                identifier(data["out_trade_no"]),
                total,
                dict(
                    payer=data.get("payer", {}).get("openid"),
                    occurredAt=data.get("success_time"),
                    provider="wechatpay",
                    eventId=identifier(body["id"], 64),
                    transactionId=transaction if paid else identifier(data["refund_id"]),
                    originalTransactionId=None if paid else transaction,
                    amount=total if paid else cents(amount["refund"]),
                    type="paid" if paid else "refunded",
                ),
            )
        except (KeyError, ValueError, TypeError, AttributeError, InvalidTag, RecursionError):
            raise APIError(400, "INVALID_WECHAT_NOTICE") from None

    async def receive(self, headers, raw, factory):
        number, total, fields = self.decode(headers, raw)
        async with factory() as session:
            row = (
                await session.execute(
                    select(Order.id, Order.total_amount).where(Order.order_no == number)
                )
            ).one_or_none()
            payer = fields.pop("payer")
            intent = (
                await session.get(CheckoutIntent, row.id)
                if row and fields["type"] == "paid"
                else None
            )
            if intent and (
                not isinstance(payer, str)
                or hashlib.sha256(payer.encode()).hexdigest() != intent.payer_hash
            ):
                raise APIError(409, "RISK_PAYER_MISMATCH")
        if row is None:
            raise APIError(404, "ORDER_NOT_FOUND")
        if total != row.total_amount:
            raise APIError(409, "PAYMENT_AMOUNT_MISMATCH")
        try:
            await accept_payment_notice(ChannelNotice(orderId=row.id, **fields), factory)
        except APIError as exc:
            # A refund can arrive before the charge. Its receipt and payout hold
            # are durable, and the matching charge will replay it under the order lock.
            if fields["type"] != "refunded" or exc.code != "ORDER_NOT_PAID":
                raise
