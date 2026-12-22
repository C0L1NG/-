"""Expiring checkout grants are separate from both account session audiences."""

import asyncio
import hashlib
import logging
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from sqlalchemy import func, select

from .controls import risk_check
from .errors import APIError
from .models import CheckoutIntent, Order, PaymentStatus, User
from .payments import ChannelNotice, accept_payment_notice
from .transfers import advance_transfer
from .wechat_pay import cents, identifier

logger = logging.getLogger("commission.channels")


def buyer_hash(openid):
    return hashlib.sha256(openid.encode()).hexdigest()


def issue(order, settings):
    try:
        identifier(order.order_no)
    except ValueError:
        raise APIError(409, "INVALID_MERCHANT_ORDER_NUMBER") from None
    if order.payment_status != PaymentStatus.PENDING or order.refund_pending:
        raise APIError(409, "ORDER_NOT_PAYABLE")
    return jwt.encode(
        dict(
            sub=str(order.id),
            aud="folio:checkout",
            iss=settings.jwt_issuer,
            exp=datetime.now(timezone.utc) + timedelta(minutes=15),
            purpose="cashier",
            tid=settings.tenant_id,
        ),
        settings.jwt_secret,
        algorithm="HS256",
    )


def resolve(token, settings):
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=["HS256"],
            audience="folio:checkout",
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "sub"]},
        )
        if payload.get("purpose") != "cashier" or payload.get("tid", "") != settings.tenant_id:
            raise ValueError
        return uuid.UUID(payload["sub"])
    except (ValueError, jwt.PyJWTError):
        raise APIError(401, "CHECKOUT_EXPIRED") from None


def payable(intent):
    return not intent or (
        intent.channel_state in ("PENDING", "NOTPAY")
        and intent.created_at >= datetime.now(timezone.utc) - timedelta(minutes=15)
    )


async def prepare(factory, merchant, order_id, openid):
    async with factory.begin() as db:
        order = await db.get(Order, order_id, with_for_update=True)
        if not order or order.payment_status != PaymentStatus.PENDING or order.refund_pending:
            raise APIError(409, "ORDER_NOT_PAYABLE")
        seller = await db.get(User, order.promoter_id, with_for_update={"read": True})
        if not seller.is_active:
            raise APIError(409, "RISK_AGENT_PAUSED")
        if await db.scalar(
            select(User.id).where(
                User.id.in_([order.promoter_id, order.attribution_parent_id]),
                User.wechat_open_id == openid,
            )
        ):
            raise APIError(409, "RISK_SELF_ORDER")
        await risk_check(db, seller.id)
        intent = await db.get(CheckoutIntent, order.id)
        if intent:
            if intent.payer_hash != buyer_hash(openid):
                raise APIError(409, "CHECKOUT_ALREADY_BOUND")
            if not payable(intent):
                raise APIError(409, "CHECKOUT_EXPIRED")
            if intent.prepay_id:
                return merchant.cashier(intent.prepay_id)
            raise APIError(409, "CHECKOUT_PENDING_VERIFICATION")
        intent = CheckoutIntent(
            order_id=order.id,
            payer_hash=buyer_hash(openid),
            next_check=datetime.now(timezone.utc) + timedelta(seconds=30),
        )
        db.add(intent)
    data = await merchant.call(
        "/v3/pay/transactions/jsapi",
        dict(
            appid=merchant.wx.app_id,
            mchid=merchant.wx.merchant_id,
            description="订单 " + order.order_no,
            out_trade_no=order.order_no,
            notify_url=merchant.notify,
            time_expire=(datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(
                timespec="seconds"
            ),
            amount=dict(total=int(order.total_amount * 100), currency="CNY"),
            payer={"openid": openid},
        ),
    )
    try:
        prepay = identifier(data.get("prepay_id"), 128)
    except ValueError:
        raise APIError(502, "INVALID_PREPAY_ID") from None
    async with factory.begin() as db:
        order = await db.get(Order, order_id, with_for_update=True)
        current = await db.get(CheckoutIntent, order.id, with_for_update=True)
        if (
            not current
            or not payable(current)
            or order.payment_status != PaymentStatus.PENDING
            or order.refund_pending
        ):
            raise APIError(409, "ORDER_NOT_PAYABLE")
        current.prepay_id = prepay
    return merchant.cashier(prepay)


async def reconcile_order(factory, merchant, order_id):
    async with factory.begin() as db:
        order = await db.get(Order, order_id)
        if not order:
            raise APIError(404, "ORDER_NOT_FOUND")
        intent = await db.get(CheckoutIntent, order_id, with_for_update=True)
        if intent:
            intent.query_version += 1
            version = intent.query_version
    wx = merchant.wx
    try:
        number = identifier(order.order_no)
    except ValueError:
        raise APIError(409, "INVALID_MERCHANT_ORDER_NUMBER") from None
    data = await merchant.call(f"/v3/pay/transactions/out-trade-no/{number}?mchid={wx.merchant_id}")
    if (
        data.get("appid") != wx.app_id
        or data.get("mchid") != wx.merchant_id
        or data.get("out_trade_no") != number
    ):
        raise APIError(409, "PAYMENT_ORDER_CONFLICT")
    state = data.get("trade_state")
    if state not in {"SUCCESS", "REFUND", "NOTPAY", "CLOSED", "REVOKED", "USERPAYING", "PAYERROR"}:
        raise APIError(502, "INVALID_CHANNEL_STATE")
    if state in ("SUCCESS", "REFUND"):
        try:
            amount = data["amount"]
            if cents(amount["total"]) != order.total_amount or amount["currency"] != "CNY":
                raise ValueError
            tx = identifier(data["transaction_id"])
            if intent and buyer_hash(data["payer"]["openid"]) != intent.payer_hash:
                raise ValueError
        except (KeyError, TypeError, ValueError, AttributeError):
            raise APIError(409, "PAYMENT_EVIDENCE_MISMATCH") from None
        if state == "SUCCESS":
            await accept_payment_notice(
                ChannelNotice(
                    orderId=order.id,
                    occurredAt=data.get("success_time"),
                    provider="wechatpay",
                    transactionId=tx,
                    eventId="query-" + tx,
                    type="paid",
                    amount=order.total_amount,
                ),
                factory,
            )
        elif (
            order.payment_reference != "wechatpay:" + tx
            or order.payment_status != PaymentStatus.REFUNDED
        ):
            # A trade state alone proves neither refund amount nor the refund identifier.
            raise APIError(409, "CHANNEL_REFUND_REVIEW_REQUIRED")
    elif order.payment_status != PaymentStatus.PENDING:
        raise APIError(409, "PAYMENT_EVIDENCE_MISMATCH")
    if intent:
        async with factory.begin() as db:
            row = await db.get(CheckoutIntent, order_id, with_for_update=True)
            if row.channel_state == "REFUND" or (
                state not in ("SUCCESS", "REFUND")
                and (
                    (
                        row.query_version != version
                        and state not in ("CLOSED", "REVOKED", "PAYERROR")
                    )
                    or row.channel_state in ("CLOSED", "REVOKED", "PAYERROR", "SUCCESS")
                )
            ):
                if row.query_version != version and row.channel_state in ("PENDING", "NOTPAY"):
                    return "REVIEW"
                return row.channel_state
            row.channel_state = state
            if state == "SUCCESS":
                row.next_check = datetime.now(timezone.utc) + timedelta(days=1)
    return state


async def check_due_order(factory, merchant):
    async with factory.begin() as db:
        intent = await db.scalar(
            select(CheckoutIntent)
            .where(
                CheckoutIntent.next_check <= func.now(),
                CheckoutIntent.created_at >= datetime.now(timezone.utc) - timedelta(days=7),
                CheckoutIntent.channel_state.not_in(("CLOSED", "REVOKED", "PAYERROR", "REFUND")),
            )
            .order_by(CheckoutIntent.next_check)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not intent:
            return False
        now = datetime.now(timezone.utc)
        intent.next_check = now + timedelta(
            seconds=60 if now - intent.created_at < timedelta(minutes=20) else 86400
        )
        order_id = intent.order_id
        expected = intent.query_version + 1
    try:
        await reconcile_order(factory, merchant, order_id)
    except Exception:
        async with factory.begin() as db:
            row = await db.get(CheckoutIntent, order_id, with_for_update=True)
            if row.query_version == expected and row.channel_state not in (
                "SUCCESS",
                "REFUND",
                "CLOSED",
                "REVOKED",
                "PAYERROR",
            ):
                row.channel_state = "REVIEW"
        raise
    return True


async def supervise(factory, merchant):
    async def cycle(action):
        while True:
            try:
                more = await action(factory, merchant)
            except Exception as exc:
                logger.error(
                    "channel_cycle_failed operation=%s error=%s",
                    action.__name__,
                    type(exc).__name__,
                )
                more = False
            await asyncio.sleep(0.25 if more else 5)

    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(cycle(check_due_order))
        tasks.create_task(cycle(advance_transfer))
