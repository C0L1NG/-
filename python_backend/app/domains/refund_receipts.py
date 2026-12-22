"""Serialize valid refund holds with payouts. Do inbox work before locking wallets."""

from sqlalchemy import select

from ..db import posting_time
from ..models import PaymentInbox, PaymentStatus, PlatformWallet, RefundResolution, Wallet


async def prepare_refund(session, order, inbox, notice):
    """Return True for a repeat of a documented false report."""
    needs_hold = (
        (
            notice.amount == order.total_amount
            or inbox.payload.get("originalTransactionId") is not None
        )
        and len(f"{notice.provider}:{notice.transactionId}") <= 128
        and order.payment_status != PaymentStatus.REFUNDED
    )
    # New event id for evidence already rejected by the reviewer.
    prior = await session.scalar(
        select(RefundResolution)
        .join(PaymentInbox, PaymentInbox.id == RefundResolution.inbox_id)
        .where(
            PaymentInbox.payload["orderId"].astext == str(order.id),
            PaymentInbox.payload["type"].astext == "refunded",
            PaymentInbox.provider == notice.provider,
            PaymentInbox.payload["transactionId"].astext == notice.transactionId,
            PaymentInbox.payload["amount"].astext == inbox.payload["amount"],
            PaymentInbox.payload["currency"].astext == notice.currency,
            RefundResolution.owning_order_id == order.id,
        )
    )
    if prior:
        session.add(
            RefundResolution(
                inbox_id=inbox.id,
                actor_id=prior.actor_id,
                owning_order_id=order.id,
                channel_reference=prior.channel_reference,
                reason=prior.reason,
            )
        )
        inbox.status, inbox.last_error, inbox.processed_at = (
            "processed",
            None,
            await posting_time(session),
        )
        await session.flush()
        return True
    if needs_hold and not order.refund_pending:
        # Payout claims and requests lock these same accounts. This
        # makes receipt of the hold and permission to pay serializable,
        # including a claim already in flight before the hold commits.
        await session.scalar(
            select(PlatformWallet).where(PlatformWallet.id == "platform").with_for_update()
        )
        owners = [order.promoter_id]
        if order.attribution_parent_id:
            owners.append(order.attribution_parent_id)
        await session.scalars(
            select(Wallet)
            .where(Wallet.user_id.in_(owners))
            .order_by(Wallet.user_id)
            .with_for_update()
        )
        order.refund_pending = True
    return False
