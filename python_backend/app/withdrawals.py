import uuid
from decimal import Decimal

from sqlalchemy import func, or_, select, text

from .errors import APIError
from .models import Order, PayoutAccount, User, UserRole, Withdrawal, WithdrawalAction
from .payout_accounts import payout_scope
from .security import verify_write_identity
from .wallets import lock_account, move_account


async def has_pending_refund(session, owner, scope):
    filters = [Order.refund_pending.is_(True)]
    if scope == "agent":
        filters.append(or_(Order.promoter_id == owner, Order.attribution_parent_id == owner))
    return await session.scalar(select(Order.id).where(*filters).limit(1)) is not None


async def assert_no_pending_refund(session, owner, scope):
    if await has_pending_refund(session, owner, scope):
        raise APIError(409, "REFUND_REVIEW_REQUIRED")


async def request_withdrawal(
    owner: uuid.UUID,
    scope: str,
    amount: Decimal,
    account_id: uuid.UUID,
    idempotency_key: str,
    session_factory,
    *,
    identity=None,
) -> Withdrawal:
    async with session_factory() as session:
        async with session.begin():
            if identity is not None:
                await verify_write_identity(session, identity)
                if identity.user_id != owner or payout_scope(identity.role) != scope:
                    raise APIError(403, "FORBIDDEN")
            else:
                # Internal callers have no HTTP identity. Serialize with role changes too.
                role = await session.scalar(
                    select(User.role).where(User.id == owner).with_for_update(key_share=True)
                )
                if role is None or payout_scope(role) != scope:
                    raise APIError(403, "FORBIDDEN")
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                {"key": f"withdrawal:{owner}:{idempotency_key}"},
            )
            previous = await session.scalar(
                select(Withdrawal).where(
                    Withdrawal.user_id == owner, Withdrawal.idempotency_key == idempotency_key
                )
            )
            if previous:
                if (previous.amount, previous.account_id, previous.account_scope) != (
                    amount,
                    account_id,
                    scope,
                ):
                    raise APIError(409, "IDEMPOTENCY_CONFLICT")
                return previous
            account = await session.scalar(
                select(PayoutAccount).where(
                    PayoutAccount.id == account_id,
                    PayoutAccount.user_id == owner,
                    PayoutAccount.account_scope == scope,
                )
            )
            if not account or not account.verified or account.status != "active":
                raise APIError(409, "VERIFIED_PAYOUT_ACCOUNT_REQUIRED")
            await lock_account(session, owner if scope == "agent" else None)
            await assert_no_pending_refund(session, owner, scope)
            withdrawal = Withdrawal(
                id=uuid.uuid4(),
                user_id=owner,
                account_scope=scope,
                amount=amount,
                account_id=account_id,
                idempotency_key=idempotency_key,
            )
            session.add(withdrawal)
            await move_account(
                session,
                owner if scope == "agent" else None,
                str(withdrawal.id),
                "withdrawal_hold",
                amount,
            )
            await session.flush()
            return withdrawal


async def review_withdrawal(
    withdrawal_id: uuid.UUID,
    admin_id: uuid.UUID,
    action: str,
    reference: str | None,
    session_factory,
    *,
    reason: str | None = None,
    failure_reference: str | None = None,
    expected_version: int | None = None,
    identity=None,
) -> Withdrawal:
    reference = reference.strip() if reference is not None else None
    reason = reason.strip() if reason is not None else None
    failure_reference = failure_reference.strip() if failure_reference is not None else None
    async with session_factory() as session:
        async with session.begin():
            if identity is not None:
                await verify_write_identity(session, identity)
            item = (
                await session.scalars(
                    select(Withdrawal).where(Withdrawal.id == withdrawal_id).with_for_update()
                )
            ).one_or_none()
            if not item:
                raise APIError(404, "WITHDRAWAL_NOT_FOUND")
            target = {"start": "processing", "confirm": "paid", "reject": "rejected"}[action]
            # Preserve old clients: rejected transferReference was a reason/failure receipt.
            rejection_reason = reason or reference if action == "reject" else None
            failure = None
            if action == "reject":
                failure = failure_reference or (reference if item.claimed_by else None)
            if action == "confirm" and not (reference and 8 <= len(reference) <= 128):
                raise APIError(409, "VERIFIED_TRANSFER_REFERENCE_REQUIRED")
            if action == "reject":
                if item.claimed_by and not (failure and 8 <= len(failure) <= 128):
                    raise APIError(409, "TRANSFER_FAILURE_REFERENCE_REQUIRED")
                if not rejection_reason or len(rejection_reason) > 256:
                    raise APIError(400, "REJECTION_REASON_REQUIRED")
            if item.status == target:
                if (item.claimed_by or item.reviewed_by) != admin_id:
                    raise APIError(409, "WITHDRAWAL_CLAIMED_BY_ANOTHER_ADMIN")
                if target == "paid" and item.payout_reference != reference:
                    raise APIError(409, "PAYOUT_REFERENCE_CONFLICT")
                if target == "rejected" and (item.rejection_reason, item.failure_reference) != (
                    rejection_reason,
                    failure,
                ):
                    raise APIError(409, "REJECTION_CONTENT_CONFLICT")
                return item
            if expected_version is not None and expected_version != item.version:
                raise APIError(409, "WITHDRAWAL_VERSION_CONFLICT")
            if item.status == "processing" and item.claimed_by != admin_id:
                raise APIError(409, "WITHDRAWAL_CLAIMED_BY_ANOTHER_ADMIN")
            if action == "start":
                if item.status != "pending":
                    raise APIError(409, "INVALID_WITHDRAWAL_STATE")
                account = await lock_account(
                    session, item.user_id if item.account_scope == "agent" else None
                )
                await assert_no_pending_refund(session, item.user_id, item.account_scope)
                if account.debt_balance > 0:
                    raise APIError(409, "REFUND_DEBT_BLOCKS_PAYOUT")
                if account.frozen_balance < item.amount:
                    raise APIError(409, "ACCOUNT_RECONCILIATION_REQUIRED")
                item.claimed_by = admin_id
            if action == "confirm" and item.status != "processing":
                raise APIError(409, "VERIFIED_TRANSFER_REFERENCE_REQUIRED")
            if action == "reject":
                if item.status not in {"pending", "processing"}:
                    raise APIError(409, "INVALID_WITHDRAWAL_STATE")
            if action != "start":
                # A refund during processing cannot erase a real channel payment.
                # Record the known channel outcome; debt remains visible for recovery.
                await move_account(
                    session,
                    item.user_id if item.account_scope == "agent" else None,
                    str(item.id),
                    "withdrawal_paid" if action == "confirm" else "withdrawal_release",
                    item.amount,
                )
            previous_status = item.status
            item.status, item.reviewed_by = target, admin_id
            item.payout_reference = reference if action == "confirm" else None
            item.rejection_reason = rejection_reason
            item.failure_reference = failure
            item.version += 1
            item.updated_at = func.now()
            session.add(
                WithdrawalAction(
                    withdrawal_id=item.id,
                    actor_id=admin_id,
                    action=action,
                    from_status=previous_status,
                    to_status=target,
                    version=item.version,
                    reference=reference if action == "confirm" else failure,
                    reason=rejection_reason,
                )
            )
            await session.flush()
            return item


async def take_over_withdrawal(
    withdrawal_id, identity, expected_version, channel_check, reason, session_factory
):
    """Transfer responsibility without changing any balance or payment status."""
    async with session_factory() as session, session.begin():
        before = await session.get(Withdrawal, withdrawal_id)
        if before is None:
            raise APIError(404, "WITHDRAWAL_NOT_FOUND")
        prior_id = before.claimed_by
        await verify_write_identity(session, identity, (prior_id,) if prior_id else ())
        item = await session.scalar(
            select(Withdrawal)
            .where(Withdrawal.id == withdrawal_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if item.status == "processing" and item.claimed_by == identity.user_id:
            last = await session.scalar(
                select(WithdrawalAction).where(
                    WithdrawalAction.withdrawal_id == item.id,
                    WithdrawalAction.version == item.version,
                )
            )
            if (
                last
                and last.action == "takeover"
                and item.version == expected_version + 1
                and (last.reference, last.reason) == (channel_check, reason)
            ):
                return item
        if item.version != expected_version or item.claimed_by != prior_id:
            raise APIError(409, "WITHDRAWAL_VERSION_CONFLICT")
        claimant = await session.get(User, prior_id, populate_existing=True) if prior_id else None
        if (
            item.status != "processing"
            or claimant is None
            or (claimant.is_active and claimant.role == UserRole.ADMIN)
        ):
            raise APIError(409, "WITHDRAWAL_TAKEOVER_UNAVAILABLE")
        item.claimed_by = identity.user_id
        item.reviewed_by = identity.user_id
        item.version += 1
        item.updated_at = func.now()
        session.add(
            WithdrawalAction(
                withdrawal_id=item.id,
                actor_id=identity.user_id,
                previous_claimant_id=prior_id,
                action="takeover",
                from_status="processing",
                to_status="processing",
                version=item.version,
                reference=channel_check,
                reason=reason,
            )
        )
        await session.flush()
        return item


def withdrawal_history_matches(item: Withdrawal, history: list[WithdrawalAction]) -> bool:
    """Pre-audit processing orders can have a first action that starts in processing."""
    if len(history) != item.version:
        return False
    if not history:
        return True
    status = history[0].from_status
    claimant = None
    if status == "processing":
        claimant = history[0].previous_claimant_id or history[0].actor_id
    for version, entry in enumerate(history, 1):
        if entry.version != version or entry.from_status != status:
            return False
        if entry.action != "takeover" and entry.previous_claimant_id is not None:
            return False
        if entry.action == "start" and status == "pending":
            claimant, status = entry.actor_id, "processing"
        elif entry.action == "takeover" and status == "processing":
            if (
                entry.previous_claimant_id != claimant
                or claimant == entry.actor_id
                or not entry.reason
                or not entry.reference
            ):
                return False
            claimant = entry.actor_id
        elif entry.action == "confirm" and status == "processing":
            if entry.actor_id != claimant or not entry.reference:
                return False
            status = "paid"
        elif entry.action == "reject" and status in ("pending", "processing"):
            if not entry.reason:
                return False
            if status == "processing" and (entry.actor_id != claimant or not entry.reference):
                return False
            status = "rejected"
        else:
            return False
        if entry.to_status != status:
            return False
    last = history[-1]
    return (
        item.status == status
        and item.reviewed_by == last.actor_id
        and item.claimed_by == claimant
        and item.payout_reference == (last.reference if status == "paid" else None)
        and item.failure_reference == (last.reference if status == "rejected" else None)
        and item.rejection_reason == (last.reason if status == "rejected" else None)
    )
