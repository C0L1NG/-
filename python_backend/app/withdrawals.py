import uuid
from decimal import Decimal

from sqlalchemy import func, select, text

from .controls import risk_check
from .domains.transfer.gate import record
from .domains.withdrawal.eligibility import (
    assert_no_pending_refund,
    require_destination,
    wallet_block,
)
from .domains.withdrawal.evidence import require_consistent
from .domains.withdrawal.evidence import withdrawal_history_matches as withdrawal_history_matches
from .errors import APIError
from .models import (
    OperatorAudit,
    PayoutAccount,
    PayoutDestinationAccess,
    PayoutReview,
    TransferJob,
    User,
    UserRole,
    Withdrawal,
    WithdrawalAction,
)
from .payout_accounts import payout_scope
from .security import verify_write_identity
from .wallets import lock_account, move_account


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
            await require_destination(session, owner, scope)
            if scope == "agent":
                await risk_check(session, owner, amount=amount)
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
    protected=False,
    merchant=None,
    channel_result=False,
    confirm_automatic=False,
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
            await require_consistent(session, item)
            review = await session.get(PayoutReview, item.id)
            job = await session.get(TransferJob, item.id, with_for_update=True)
            if job and not channel_result:
                raise APIError(409, "CHANNEL_OWNS_TRANSFER")
            if channel_result:
                if (
                    not job
                    or job.state not in ("waiting", "unknown")
                    or item.status != "processing"
                    or item.claimed_by != admin_id
                ):
                    raise APIError(409, "TRANSFER_STATE_CHANGED")
                from .domains.transfer.evidence import conflict

                if await conflict(session, item.id):
                    raise APIError(409, "TRANSFER_STATE_CHANGED")
                bill = reference or failure_reference
                if job.bill_no and job.bill_no != bill:
                    raise APIError(409, "TRANSFER_BILL_MISMATCH")
                job.bill_no = bill
                job.state = "success" if action == "confirm" else "failed"
                job.package = None
                job.updated_at = func.now()
                session.add(
                    OperatorAudit(operation="transfer." + job.state, target=item.id, status=200)
                )
            if protected and action in ("approve", "start"):
                if admin_id == item.user_id:
                    raise APIError(409, "SELF_APPROVAL_FORBIDDEN")
                if expected_version != item.version or item.status != "pending":
                    raise APIError(409, "WITHDRAWAL_VERSION_CONFLICT")
                if action == "approve":
                    if review and review.reviewer_id != admin_id:
                        raise APIError(409, "ALREADY_APPROVED")
                    if not review:
                        await require_destination(
                            session, item.user_id, item.account_scope, item.id
                        )
                        await assert_no_pending_refund(session, item.user_id, item.account_scope)
                        session.add(
                            PayoutReview(
                                withdrawal_id=item.id, reviewer_id=admin_id, version=item.version
                            )
                        )
                        session.add(
                            OperatorAudit(
                                actor_id=admin_id,
                                operation="withdrawal.approve",
                                target=item.id,
                                status=200,
                            )
                        )
                    return item
                if not review or review.version != item.version or admin_id == review.reviewer_id:
                    raise APIError(409, "SECOND_REVIEWER_REQUIRED")
                prior = await session.get(User, review.reviewer_id, with_for_update={"read": True})
                if not prior or prior.role != UserRole.ADMIN or not prior.is_active:
                    raise APIError(409, "APPROVAL_INACTIVE")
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
                await require_destination(session, item.user_id, item.account_scope, item.id)
                account = await lock_account(
                    session, item.user_id if item.account_scope == "agent" else None
                )
                block = await wallet_block(session, item.user_id, item.account_scope, account, item)
                if block:
                    raise APIError(409, block)
                if confirm_automatic and not (
                    protected and merchant and merchant.transfer and item.account_scope == "agent"
                ):
                    raise APIError(409, "PAYOUT_MODE_CHANGED")
                if protected and merchant and merchant.transfer and item.account_scope == "agent":
                    dest = await session.get(PayoutAccount, item.account_id)
                    if confirm_automatic != bool(dest and dest.provider == "wechat"):
                        raise APIError(409, "PAYOUT_MODE_CHANGED")
                    if dest and dest.provider == "wechat":
                        if (
                            not dest.verified
                            or dest.user_id != item.user_id
                            or dest.account_scope != "agent"
                            or dest.status not in ("active", "retired")
                        ):
                            raise APIError(409, "VERIFIED_PAYOUT_ACCOUNT_REQUIRED")
                        if item.amount * 100 > merchant.transfer["max_fen"]:
                            raise APIError(409, "RISK_TRANSFER_LIMIT")
                        session.add(
                            TransferJob(
                                withdrawal_id=item.id,
                                merchant=merchant.wx.merchant_id,
                                app_id=merchant.wx.app_id,
                            )
                        )
                if protected:
                    await record(
                        session,
                        item,
                        review.reviewer_id,
                        admin_id,
                        merchant if confirm_automatic else None,
                        item.version + 1,
                    )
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
        await require_consistent(session, item)
        if await session.get(TransferJob, item.id):
            raise APIError(409, "CHANNEL_OWNS_TRANSFER")
        review = await session.get(PayoutReview, item.id)
        if review and identity.user_id in (review.reviewer_id, item.user_id):
            raise APIError(409, "SECOND_REVIEWER_REQUIRED")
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


async def release_destination(withdrawal_id, expected_version, identity, session_factory):
    """Release the original verified destination only to the current operator."""
    async with session_factory() as session, session.begin():
        await verify_write_identity(session, identity)
        item = await session.get(Withdrawal, withdrawal_id, with_for_update=True)
        if item is None:
            raise APIError(404, "WITHDRAWAL_NOT_FOUND")
        if await session.get(TransferJob, item.id):
            raise APIError(409, "CHANNEL_OWNS_TRANSFER")
        if item.version != expected_version or item.status != "processing":
            raise APIError(409, "WITHDRAWAL_VERSION_CONFLICT")
        if item.claimed_by != identity.user_id:
            raise APIError(403, "WITHDRAWAL_CLAIMED_BY_ANOTHER_ADMIN")
        await require_destination(session, item.user_id, item.account_scope, item.id)
        account = await session.get(PayoutAccount, item.account_id, with_for_update={"read": True})
        # A verified replacement applies to future requests only.
        if (
            not account
            or account.user_id != item.user_id
            or account.account_scope != item.account_scope
            or not account.verified
            or account.status not in ("active", "retired")
        ):
            raise APIError(409, "VERIFIED_PAYOUT_ACCOUNT_REQUIRED")
        wallet = await lock_account(
            session, item.user_id if item.account_scope == "agent" else None
        )
        await require_consistent(session, item)
        block = await wallet_block(session, item.user_id, item.account_scope, wallet, item)
        if block:
            raise APIError(409, block)
        session.add(
            PayoutDestinationAccess(
                withdrawal_id=item.id, actor_id=identity.user_id, version=item.version
            )
        )
        return {
            "withdrawalId": str(item.id),
            "version": item.version,
            "accountReference": account.account_reference,
        }
