"""Order-wide serialization also covers merchant evidence received before creation."""

from decimal import Decimal

from sqlalchemy import select, text

from .models import PaymentInbox


async def lock_order_events(session, order_id):
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"order-events:{order_id}"},
    )


def refund_key(row):
    return f"{row.provider}:{row.payload['transactionId']}"


async def pending_refund(session, order):
    return next(iter(await pending_refunds(session, order)), None)


async def pending_refunds(session, order, *, lock=False):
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
    return [
        r
        for r in receipts
        if Decimal(r.payload["amount"]) == order.total_amount
        and r.payload["currency"] == "CNY"
        and len(refund_key(r)) <= 128
    ]
