"""Catch stranded holds and exhausted duplicates, including pre-upgrade rows."""

from sqlalchemy import String, cast, exists, select

from ..models import Order, PaymentInbox, PaymentStatus, ReconciliationCase, Refund


def stranded_orders():
    active = exists(
        select(1)
        .select_from(PaymentInbox)
        .join(ReconciliationCase, ReconciliationCase.inbox_id == PaymentInbox.id)
        .where(
            PaymentInbox.payload["orderId"].astext == cast(Order.id, String),
            ReconciliationCase.status != "resolved",
            PaymentInbox.last_error.in_(("MULTIPLE_REFUND_CONFLICT", "REFUND_ORDER_CONFLICT")),
        )
    )
    return select(Order.id).where(Order.refund_pending.is_(True), ~active)


def stale_duplicates():
    return (
        select(PaymentInbox.id)
        .join(Order, PaymentInbox.payload["orderId"].astext == cast(Order.id, String))
        .join(Refund, Refund.order_id == Order.id)
        .where(
            Order.payment_status == PaymentStatus.REFUNDED,
            PaymentInbox.status == "failed",
            PaymentInbox.last_error == "ORDER_NOT_PAID",
            PaymentInbox.payload["type"].astext == "refunded",
            Refund.payment_reference
            == PaymentInbox.provider + ":" + PaymentInbox.payload["transactionId"].astext,
            PaymentInbox.payload["currency"].astext == "CNY",
            PaymentInbox.payload["amount"].astext == cast(Order.total_amount, String),
        )
    )


async def audit_refunds(session):
    issues = [
        f"Order {order_id}: refund hold without active review case"
        for order_id in await session.scalars(stranded_orders())
    ]
    issues.extend(
        f"Refund event {item}: unprocessed duplicate of posted refund"
        for item in await session.scalars(stale_duplicates())
    )
    return issues
