"""One claim per order, anchored to the verified payment awaiting a refund decision."""

import hashlib
import uuid

from sqlalchemy import select

from ..db import posting_time
from ..errors import APIError
from ..models import Order, PaymentEvent, PaymentInbox, ReconciliationCase, RefundResolution
from ..order_events import lock_order_events, pending_refunds, refund_key
from ..security import verify_write_identity

MULTIPLE = "MULTIPLE_REFUND_CONFLICT"


async def open_case(session, event):
    # The order advisory lock spans settlement rollback and case creation.
    order_id = event.payload["orderId"]
    active = await session.scalar(
        select(PaymentInbox.id).where(
            PaymentInbox.payload["orderId"].astext == order_id,
            PaymentInbox.last_error == MULTIPLE,
            PaymentInbox.status == "failed",
            PaymentInbox.id != event.id,
        )
    )
    if active:
        event.last_error = "REFUND_REVIEW_REQUIRED"
        return
    order = await session.get(Order, uuid.UUID(order_id), with_for_update=True)
    order.refund_pending = True
    detail = f"Order {order_id}: multiple refunds awaiting verification on payment {event.id}"
    session.add(
        ReconciliationCase(
            id=hashlib.sha256(detail.encode()).hexdigest(), inbox_id=event.id, detail=detail
        )
    )


def evidence(receipts):
    entries = {}
    version = hashlib.sha256()
    for row in receipts:
        version.update(row.id.bytes)
        version.update(row.payload_hash.encode())
        entries.setdefault(
            refund_key(row),
            {"id": str(row.id), "reference": refund_key(row), "amount": row.payload["amount"]},
        )
    return {"version": version.hexdigest(), "refunds": list(entries.values())}


async def decide(factory, identity, inbox_id, body, replay):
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
        if (
            event.last_error != MULTIPLE
            or event.status != "failed"
            or event.payload["type"] != "paid"
        ):
            raise APIError(409, "REVIEW_CHANGED")
        case = await session.scalar(
            select(ReconciliationCase)
            .where(ReconciliationCase.inbox_id == event.id)
            .with_for_update()
        )
        if not case or case.status != "acknowledged" or case.acknowledged_by != identity.user_id:
            raise APIError(409, "CASE_CLAIM_REQUIRED")
        order = await session.get(Order, order_id, with_for_update=True)
        receipts = await pending_refunds(session, order, lock=True)
        snapshot = evidence(receipts)
        if snapshot["version"] != body.expectedVersion or any(
            r.last_error == "REFUND_ORDER_CONFLICT" for r in receipts
        ):
            raise APIError(409, "REVIEW_CHANGED")
        choices = {item["id"]: item["reference"] for item in snapshot["refunds"]}
        if body.validRefund != "none" and body.validRefund not in choices:
            raise APIError(409, "INVALID_REFUND_SELECTION")
        valid = choices.get(body.validRefund)
        now = await posting_time(session)
        for row in [event, *receipts]:
            if row is not event:
                if refund_key(row) == valid:
                    continue
                row.status, row.last_error, row.processed_at = "processed", None, now
            session.add(
                RefundResolution(
                    inbox_id=row.id,
                    actor_id=identity.user_id,
                    owning_order_id=order.id,
                    channel_reference=body.channelReference,
                    reason=body.reason,
                )
            )
        # Repeated deliveries of the same verified charge may have exhausted retries too.
        copies = await session.scalars(
            select(PaymentInbox)
            .where(
                PaymentInbox.provider == event.provider,
                PaymentInbox.id != event.id,
                PaymentInbox.payload["type"].astext == "paid",
                PaymentInbox.payload["transactionId"].astext == event.payload["transactionId"],
                PaymentInbox.payload["orderId"].astext == str(order.id),
                PaymentInbox.payload["amount"].astext == event.payload["amount"],
                PaymentInbox.payload["currency"].astext == "CNY",
                PaymentInbox.status == "failed",
                PaymentInbox.last_error == "REFUND_REVIEW_REQUIRED",
            )
            .with_for_update()
        )
        for copy in copies:
            session.add(
                PaymentEvent(
                    provider=copy.provider,
                    event_id=copy.event_id,
                    payload_hash=copy.payload_hash,
                    order_id=order.id,
                    event_type="paid",
                    created_at=now,
                )
            )
            copy.status, copy.last_error, copy.processed_at = "processed", None, now
        order.refund_pending = bool(valid)
        await session.flush()
        # Replay in the SAME transaction. Any mismatch rolls the decision back.
        await replay(session, event)
        event.status, event.last_error, event.processed_at = "processed", None, now
        case.status, case.resolved_at = "resolved", now
        return str(order.id)
