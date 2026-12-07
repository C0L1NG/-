"""Order-wide serialization also covers merchant evidence received before creation."""

from decimal import Decimal

from sqlalchemy import select, text

from .models import PaymentInbox


async def lock_order_events(session, order_id):
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"order-events:{order_id}"},
    )


async def pending_refund(session, order):
    receipts = await session.scalars(
        select(PaymentInbox)
        .where(
            PaymentInbox.payload["orderId"].astext == str(order.id),
            PaymentInbox.payload["type"].astext == "refunded",
            PaymentInbox.status != "processed",
        )
        .order_by(PaymentInbox.created_at, PaymentInbox.id)
    )
    for receipt in receipts:
        payload = receipt.payload
        if (
            Decimal(payload["amount"]) == order.total_amount
            and payload["currency"] == "CNY"
            and len(f"{payload['provider']}:{payload['transactionId']}") <= 128
        ):
            return payload
    return None
