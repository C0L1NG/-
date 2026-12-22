"""Shared guards for new disbursements. Channel results must still be recordable."""

from sqlalchemy import or_, select, text

from ...errors import APIError
from ...models import DestinationHold, Order, PayoutControl, User
from ...payout_accounts import payout_scope


async def has_pending_refund(session, owner, scope):
    filters = [Order.refund_pending.is_(True)]
    if scope == "agent":
        filters.append(or_(Order.promoter_id == owner, Order.attribution_parent_id == owner))
    return await session.scalar(select(Order.id).where(*filters).limit(1)) is not None


async def assert_no_pending_refund(session, owner, scope):
    if await has_pending_refund(session, owner, scope):
        raise APIError(409, "REFUND_REVIEW_REQUIRED")


async def destination_block(session, owner, scope, withdrawal_id=None, *, lock=False):
    query = select(User).where(User.id == owner)
    if lock:
        query = query.with_for_update(read=True).execution_options(populate_existing=True)
    user = await session.scalar(query)
    if not user or not user.is_active or payout_scope(user.role) != scope:
        return "PAYOUT_SUSPENDED"
    control = await session.get(PayoutControl, owner)
    if control and control.paused:
        return "PAYOUT_SUSPENDED"
    if await session.scalar(
        text("""SELECT EXISTS (
        SELECT FROM reconciliation_cases c JOIN withdrawals w
        ON c.detail='Withdrawal '||w.id::text||': transfer evidence mismatch'
        WHERE c.status<>'resolved' AND w.user_id=:owner AND w.account_scope=:scope)"""),
        dict(owner=owner, scope=scope),
    ):
        return "PAYOUT_SUSPENDED"
    if withdrawal_id and await session.get(DestinationHold, withdrawal_id):
        return "LEGACY_DESTINATION_REVIEW"
    return None


async def require_destination(session, owner, scope, withdrawal_id=None):
    reason = await destination_block(session, owner, scope, withdrawal_id, lock=True)
    if reason:
        raise APIError(409, reason)


async def wallet_block(session, owner, scope, wallet, item=None):
    if await has_pending_refund(session, owner, scope):
        return "REFUND_REVIEW_REQUIRED"
    if wallet.debt_balance > 0:
        return "REFUND_DEBT_BLOCKS_PAYOUT"
    if item is not None and wallet.frozen_balance < item.amount:
        return "ACCOUNT_RECONCILIATION_REQUIRED"
    if item is None and wallet.balance <= 0:
        return "INSUFFICIENT_BALANCE"
    return None
