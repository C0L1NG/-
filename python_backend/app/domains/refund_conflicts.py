"""Only a documented, misdirected channel event may leave quarantine."""

import uuid

from sqlalchemy import select

from ..db import posting_time
from ..errors import APIError
from ..models import Order, PaymentInbox, PaymentStatus, Refund, RefundResolution
from ..order_events import lock_order_events, pending_refund
from ..security import verify_write_identity


def conflict_detail(order_id, event_id):
    return f"Order {order_id}: refund conflict on event {event_id}"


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
            or event.last_error != "REFUND_ORDER_CONFLICT"
            or event.payload["type"] != "refunded"
        ):
            raise APIError(409, "NO_REFUND_CONFLICT")
        channel_key = event.provider + ":" + event.payload["transactionId"]
        owner = await session.scalar(
            select(Refund.order_id).where(Refund.payment_reference == channel_key)
        )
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
        await session.flush()
        if order.payment_status != PaymentStatus.REFUNDED:
            order.refund_pending = bool(await pending_refund(session, order))
        return str(owner)
