"""Order-wide serialization also covers merchant evidence received before creation."""

from decimal import Decimal

from sqlalchemy import select, text

from .errors import APIError
from .models import PaymentInbox


async def lock_order_events(session, order_id):
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"order-events:{order_id}"},
    )


async def pending_refund(session, order, *, lock=False):
    query = (
        select(PaymentInbox)
        .where(
            PaymentInbox.payload["orderId"].astext == str(order.id),
            PaymentInbox.payload["type"].astext == "refunded",
            PaymentInbox.status != "processed",
        )
        .order_by(PaymentInbox.created_at, PaymentInbox.id)
    )
    receipts = await session.scalars(query.with_for_update() if lock else query)
    match = None
    for receipt in receipts:
        payload = receipt.payload
        if (
            Decimal(payload["amount"]) == order.total_amount
            and payload["currency"] == "CNY"
            and len(f"{payload['provider']}:{payload['transactionId']}") <= 128
        ):
            if not lock:
                return receipt
            if match is not None and (match.provider, match.payload["transactionId"]) != (
                receipt.provider,
                payload["transactionId"],
            ):
                raise APIError(409, "REFUND_REVIEW_REQUIRED")
            match = match or receipt
    return match
