"""Only a documented, misdirected channel event may leave quarantine."""

import hashlib
import uuid

from sqlalchemy import select

from ..db import posting_time
from ..errors import APIError
from ..models import (
    Order,
    PaymentInbox,
    PaymentStatus,
    ReconciliationCase,
    Refund,
    RefundResolution,
)
from ..order_events import lock_order_events, pending_refund
from ..security import verify_write_identity
from .refund_cases import MULTIPLE

CONFLICT_CODES = ("REFUND_ORDER_CONFLICT", "PAYMENT_ORDER_CONFLICT", MULTIPLE)


async def channel_owner(session, event):
    key = event.provider + ":" + event.payload["transactionId"]
    statement = (
        select(Order.id).where(Order.payment_reference == key)
        if event.payload["type"] == "paid"
        else select(Refund.order_id).where(Refund.payment_reference == key)
    )
    return await session.scalar(statement)


async def quarantine(session, event):
    # Caller holds the inbox lock. Keep the original case IDs for older clients.
    kind = "payment" if event.payload["type"] == "paid" else "refund"
    detail = f"Order {event.payload['orderId']}: {kind} conflict on event {event.id}"
    session.add(
        ReconciliationCase(
            id=hashlib.sha256(detail.encode()).hexdigest(), inbox_id=event.id, detail=detail
        )
    )


async def resolve_conflict(factory, identity, inbox_id, reference, reason):
    async with factory.begin() as session:
        await verify_write_identity(session, identity)
        event = await session.get(PaymentInbox, inbox_id)
        if not event:
            raise APIError(404, "PAYMENT_INBOX_NOT_FOUND")
        order_id = uuid.UUID(event.payload["orderId"])
        await lock_order_events(session, order_id)
        event = await session.get(
            PaymentInbox, inbox_id, with_for_update=True, populate_existing=True
        )
        prior = await session.get(RefundResolution, inbox_id)
        if prior:
            if (prior.channel_reference, prior.reason, prior.actor_id) != (
                reference,
                reason,
                identity.user_id,
            ):
                raise APIError(409, "EVIDENCE_CONFLICT")
            return str(prior.owning_order_id)
        if (
            event.status != "failed"
            or event.last_error not in CONFLICT_CODES
            or event.last_error == MULTIPLE
        ):
            raise APIError(409, "NO_REFUND_CONFLICT")
        case = await session.scalar(
            select(ReconciliationCase)
            .where(ReconciliationCase.inbox_id == inbox_id)
            .with_for_update()
        )
        if not case or case.status != "acknowledged" or case.acknowledged_by != identity.user_id:
            raise APIError(409, "CASE_CLAIM_REQUIRED")
        owner = await channel_owner(session, event)
        order = await session.get(Order, order_id, with_for_update=True)
        if owner is None or owner == order_id or order is None:
            raise APIError(409, "REFUND_REVIEW_REQUIRED")
        session.add(
            RefundResolution(
                inbox_id=event.id,
                actor_id=identity.user_id,
                owning_order_id=owner,
                channel_reference=reference,
                reason=reason,
            )
        )
        event.status = "processed"
        event.last_error = None
        event.processed_at = await posting_time(session)
        case.status = "resolved"
        case.resolved_at = event.processed_at
        await session.flush()
        if event.payload["type"] == "refunded" and order.payment_status != PaymentStatus.REFUNDED:
            order.refund_pending = bool(await pending_refund(session, order))
        return str(owner)
