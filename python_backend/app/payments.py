"""Verified merchant events; never treat a browser's 'paid' flag as payment."""

import hashlib
import hmac
import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .commission import settle_locked_order
from .db import posting_time
from .domains.channel_conflicts import CONFLICT_CODES, quarantine
from .domains.refund_cases import MULTIPLE, open_case
from .domains.refund_receipts import prepare_refund
from .errors import APIError
from .models import (
    CommissionLog,
    Order,
    PaymentEvent,
    PaymentInbox,
    PaymentStatus,
    PlatformCommissionLog,
    Refund,
    RefundResolution,
    SettlementStatus,
)
from .order_events import lock_order_events, pending_refunds, refund_key
from .security import verify_write_identity
from .wallets import move_account


class PaymentNotice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(min_length=1, max_length=40, pattern=r"^[a-zA-Z0-9_-]+$")
    eventId: str = Field(min_length=1, max_length=128)
    orderId: uuid.UUID
    type: Literal["paid", "refunded"]
    transactionId: str = Field(min_length=1, max_length=128)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    currency: Literal["CNY"] = "CNY"


class ChannelNotice(PaymentNotice):
    """Internal evidence only. Keep additional fields out of the gateway contract."""

    occurredAt: datetime | None = None
    originalTransactionId: str | None = Field(default=None, min_length=1, max_length=64)


def verify_merchant_signature(secret: str, raw: bytes, timestamp: str, signature: str) -> None:
    if len(secret) < 32:
        raise APIError(501, "PAYMENT_CHANNEL_NOT_CONFIGURED")
    try:
        if abs(time.time() - int(timestamp)) > 300:
            raise ValueError("expired")
    except ValueError as exc:
        raise APIError(401, "INVALID_PAYMENT_SIGNATURE") from exc
    expected = hmac.new(
        secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256
    ).hexdigest()
    if not signature.isascii() or not hmac.compare_digest(expected, signature):
        raise APIError(401, "INVALID_PAYMENT_SIGNATURE")


async def reverse_locked_order(
    session: AsyncSession, order: Order, reference: str, *, posted_at: datetime
) -> dict:
    # Serialize even when two different orders receive the same channel reference.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
        {"key": "refund:" + reference},
    )
    owner = await session.scalar(
        select(Refund.order_id).where(Refund.payment_reference == reference)
    )
    if owner is not None and owner != order.id:
        raise APIError(409, "REFUND_ORDER_CONFLICT")
    if order.payment_status == PaymentStatus.REFUNDED:
        prior = await session.scalar(select(Refund).where(Refund.order_id == order.id))
        if prior is None:
            raise APIError(409, "LEGACY_REFUND_RECONCILIATION_REQUIRED")
        if prior and prior.payment_reference != reference:
            raise APIError(409, "REFUND_REFERENCE_CONFLICT")
        return {"status": "already_refunded", "orderId": str(order.id)}
    if order.payment_status != PaymentStatus.PAID:
        raise APIError(409, "ORDER_NOT_PAID")
    platform_amount = agent_amount = Decimal("0.00")
    logs = []
    if order.settlement_status == SettlementStatus.SETTLED:
        platform = await session.scalar(
            select(PlatformCommissionLog).where(PlatformCommissionLog.order_id == order.id)
        )
        logs = (
            await session.scalars(select(CommissionLog).where(CommissionLog.order_id == order.id))
        ).all()
        if platform is None or not logs:
            raise APIError(409, "ACCOUNT_RECONCILIATION_REQUIRED")
        platform_amount = platform.commission_amount
        agent_amount = sum(log.commission_amount for log in logs)
    elif order.settlement_status != SettlementStatus.PENDING:
        raise APIError(409, "INVALID_REFUND_STATE")
    session.add(
        Refund(
            order_id=order.id,
            payment_reference=reference,
            total_amount=order.total_amount,
            platform_amount=platform_amount,
            agent_amount=agent_amount,
            created_at=posted_at,
        )
    )
    order.payment_status = PaymentStatus.REFUNDED
    order.refund_pending = False
    order.settlement_status = SettlementStatus.REVERSED
    order.refunded_at = posted_at
    order.updated_at = posted_at
    if logs:
        # Same write and lock order as settlement. These writes are still
        # rolled back with the savepoint if any wallet cannot be debited.
        await session.flush()
        await move_account(
            session, None, str(order.id), "refund", platform_amount, posted_at=posted_at
        )
        for log in sorted(logs, key=lambda item: item.recipient_id.hex):
            await move_account(
                session,
                log.recipient_id,
                str(order.id),
                "refund",
                log.commission_amount,
                posted_at=posted_at,
            )
    return {"status": "refunded", "orderId": str(order.id)}


async def accept_payment_notice(notice: PaymentNotice, session_factory) -> dict:
    """Only call after signature verification (or from trusted internal code)."""
    canonical = notice.model_dump(mode="json", exclude_none=True)
    occurred = canonical.pop("occurredAt", None)
    canonical["amount"] = format(notice.amount, ".2f")
    payload_hash = hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()
    # Receipt commits independently. A settlement rollback must not lose merchant evidence.
    async with session_factory() as session:
        async with session.begin():
            await lock_order_events(session, notice.orderId)
            # Serialize durable receipt with settlement. Once a valid refund is
            # committed, manual settlement and new payouts must respect its hold.
            order = await session.scalar(
                select(Order).where(Order.id == notice.orderId).with_for_update()
            )
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": f"payment:{notice.provider}:{notice.eventId}"},
            )
            inbox = await session.scalar(
                select(PaymentInbox).where(
                    PaymentInbox.provider == notice.provider,
                    PaymentInbox.event_id == notice.eventId,
                )
            )
            if occurred and order and notice.provider == "wechatpay":
                if not notice.occurredAt.tzinfo:
                    raise APIError(409, "INVALID_CHANNEL_TIME")
                await session.execute(
                    text("""INSERT INTO channel_times(reference,refund,order_id,occurred_at)
                    VALUES(:ref,:refund,:id,:ts) ON CONFLICT DO NOTHING"""),
                    dict(
                        ref="wechatpay:" + notice.transactionId,
                        refund=notice.type == "refunded",
                        id=order.id,
                        ts=notice.occurredAt,
                    ),
                )
            if inbox:
                if inbox.payload_hash != payload_hash:
                    raise APIError(409, "PAYMENT_EVENT_CONFLICT")
                if notice.type == "refunded" and await session.get(RefundResolution, inbox.id):
                    # Re-delivery must never reinstate a resolved, misdirected hold.
                    return {"status": "already_processed", "orderId": str(notice.orderId)}
            else:
                inbox = PaymentInbox(
                    provider=notice.provider,
                    event_id=notice.eventId,
                    payload_hash=payload_hash,
                    payload=canonical,
                )
                session.add(inbox)
                await session.flush()
            if notice.type == "refunded" and order and inbox.status != "processed":
                if await prepare_refund(session, order, inbox, notice):
                    return {"status": "already_processed", "orderId": str(notice.orderId)}
            inbox_id = inbox.id
    return await process_payment_inbox(inbox_id, session_factory)


async def process_payment_inbox(
    inbox_id: uuid.UUID, session_factory, *, due_only=False, identity=None
) -> dict:
    failure = None
    async with session_factory() as session:
        async with session.begin():
            if identity is not None:
                await verify_write_identity(session, identity)
            receipt = await session.get(PaymentInbox, inbox_id)
            if receipt is None:
                raise APIError(404, "PAYMENT_INBOX_NOT_FOUND")
            await lock_order_events(session, receipt.payload["orderId"])
            inbox = await session.scalar(
                select(PaymentInbox)
                .where(PaymentInbox.id == inbox_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if inbox is None:
                raise APIError(404, "PAYMENT_INBOX_NOT_FOUND")
            notice = ChannelNotice.model_validate(inbox.payload)
            if inbox.status == "processed":
                return {"status": "already_processed", "orderId": str(notice.orderId)}
            if inbox.last_error in CONFLICT_CODES:
                raise APIError(409, inbox.last_error)
            if due_only and (
                inbox.attempts >= 20 or inbox.next_attempt_at > datetime.now(timezone.utc)
            ):
                return {"status": "deferred", "orderId": str(notice.orderId)}
            inbox.attempts += 1
            try:
                async with session.begin_nested():
                    result = await replay_receipt(session, inbox)
                    await session.flush()
                inbox.status, inbox.last_error = "processed", None
                inbox.processed_at = datetime.now(timezone.utc)
            except Exception as exc:
                failure = exc
                inbox.status = "failed"
                inbox.last_error = exc.code if isinstance(exc, APIError) else type(exc).__name__
                if inbox.last_error == "REFUND_ORDER_CONFLICT" and notice.type == "paid":
                    # A refund received before payment must be resolved on its own inbox entry.
                    inbox.last_error = "REFUND_REVIEW_REQUIRED"
                if inbox.last_error == MULTIPLE:
                    await open_case(session, inbox)
                elif inbox.last_error in CONFLICT_CODES:
                    await quarantine(session, inbox)
                if isinstance(exc, APIError) and exc.code == "INVALID_PAYMENT_REFERENCE":
                    # Preserve invalid evidence for audit, but do not auto-retry it.
                    inbox.attempts = max(inbox.attempts, 20)
                inbox.next_attempt_at = datetime.now(timezone.utc) + timedelta(
                    seconds=min(3600, 30 * 2 ** min(inbox.attempts - 1, 7))
                )
            await session.flush()
    if failure is not None:
        raise failure
    return result


async def replay_receipt(session, event):
    return await apply_payment_notice(
        ChannelNotice.model_validate(event.payload), event.payload_hash, session
    )


async def apply_payment_notice(notice: ChannelNotice, payload_hash: str, session: AsyncSession):
    previous = await session.scalar(
        select(PaymentEvent).where(
            PaymentEvent.provider == notice.provider,
            PaymentEvent.event_id == notice.eventId,
        )
    )
    if previous:
        if previous.payload_hash != payload_hash:
            raise APIError(409, "PAYMENT_EVENT_CONFLICT")
        return {"status": "already_processed", "orderId": str(previous.order_id)}
    order = (
        await session.scalars(select(Order).where(Order.id == notice.orderId).with_for_update())
    ).one_or_none()
    if order is None:
        raise APIError(404, "ORDER_NOT_FOUND")
    if notice.amount != order.total_amount:
        raise APIError(
            409,
            "PAYMENT_AMOUNT_MISMATCH",
            "Only full payment/full refund events are supported",
        )
    reference = f"{notice.provider}:{notice.transactionId}"
    if len(reference) > 128:
        raise APIError(400, "INVALID_PAYMENT_REFERENCE")
    posted_at = await posting_time(session)
    # Stage the event in the same savepoint before locking any wallet.
    session.add(
        PaymentEvent(
            provider=notice.provider,
            event_id=notice.eventId,
            payload_hash=payload_hash,
            order_id=order.id,
            event_type=notice.type,
            created_at=posted_at,
        )
    )
    if notice.type == "paid":
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
            {"key": "charge:" + reference},
        )
        owner = await session.scalar(select(Order.id).where(Order.payment_reference == reference))
        if owner is not None and owner != order.id:
            raise APIError(409, "PAYMENT_ORDER_CONFLICT")
        if order.payment_reference and order.payment_reference != reference:
            raise APIError(409, "PAYMENT_REFERENCE_CONFLICT")
        if order.payment_status == PaymentStatus.REFUNDED:
            # A late duplicate payment fact cannot resurrect a completed refund.
            result = {"status": "already_refunded", "orderId": str(order.id)}
        else:
            if order.payment_status not in {PaymentStatus.PENDING, PaymentStatus.PAID}:
                raise APIError(409, "INVALID_PAYMENT_STATE")
            order.payment_status = PaymentStatus.PAID
            order.payment_reference = reference
            order.paid_at = order.paid_at or posted_at
            try:
                await session.flush()
            except IntegrityError as exc:
                # Older workers may not yet participate in the charge advisory lock.
                source = getattr(exc.orig, "__cause__", None) or exc.orig
                if (
                    getattr(source, "sqlstate", None) == "23505"
                    and getattr(source, "constraint_name", None) == "orders_payment_reference_key"
                ):
                    raise APIError(409, "PAYMENT_ORDER_CONFLICT") from exc
                raise
            receipts = await pending_refunds(session, order, lock=True)
            if order.refund_pending or receipts:
                if not receipts or any(r.last_error in CONFLICT_CODES for r in receipts):
                    raise APIError(409, "REFUND_REVIEW_REQUIRED")
                if any(
                    r.payload.get("originalTransactionId")
                    and f"{r.provider}:{r.payload['originalTransactionId']}" != reference
                    for r in receipts
                ):
                    raise APIError(409, "REFUND_PAYMENT_MISMATCH")
                if len({refund_key(r) for r in receipts}) > 1:
                    raise APIError(409, MULTIPLE)
                result = await reverse_locked_order(
                    session, order, refund_key(receipts[0]), posted_at=posted_at
                )
                for receipt in receipts:
                    session.add(
                        PaymentEvent(
                            provider=receipt.provider,
                            event_id=receipt.event_id,
                            payload_hash=receipt.payload_hash,
                            order_id=order.id,
                            event_type="refunded",
                            created_at=posted_at,
                        )
                    )
                    receipt.status, receipt.last_error, receipt.processed_at = (
                        "processed",
                        None,
                        posted_at,
                    )
            else:
                result = await settle_locked_order(
                    session, order, posted_at=posted_at, locked_refunds=receipts
                )
    else:
        if (
            notice.originalTransactionId
            and order.payment_status != PaymentStatus.PENDING
            and order.payment_reference != f"{notice.provider}:{notice.originalTransactionId}"
        ):
            raise APIError(409, "REFUND_PAYMENT_MISMATCH")
        result = await reverse_locked_order(session, order, reference, posted_at=posted_at)
    return result


async def retry_payment_inbox(session_factory, limit=100):
    """Bounded batch. Locks serialize workers; one failing event never stops the batch."""
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    async with session_factory() as session:
        ids = (
            await session.scalars(
                select(PaymentInbox.id)
                .where(
                    PaymentInbox.status != "processed",
                    PaymentInbox.attempts < 20,
                    *(PaymentInbox.last_error.is_distinct_from(code) for code in CONFLICT_CODES),
                    PaymentInbox.next_attempt_at <= datetime.now(timezone.utc),
                )
                .order_by(PaymentInbox.next_attempt_at, PaymentInbox.id)
                .limit(limit)
            )
        ).all()
    failures = 0
    for inbox_id in ids:
        try:
            await process_payment_inbox(inbox_id, session_factory, due_only=True)
        except Exception:
            failures += 1
    return {"attempted": len(ids), "failed": failures}
