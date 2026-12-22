"""Replace invalid approval only before a durable dispatch reservation."""

from sqlalchemy import func, select

from ...errors import APIError
from ...models import OperatorAudit, TransferJob, User, UserRole, Withdrawal, WithdrawalAction
from ...security import verify_write_identity
from ..withdrawal.evidence import require_consistent
from .gate import record, state
from .gate import version as approval_version


async def replace_approval(factory, identity, wid, version, reason, merchant, epoch=None):
    async with factory.begin() as db:
        await verify_write_identity(db, identity)
        gate = await state(db, " FOR SHARE")
        if epoch is not None and (
            gate.epoch != epoch
            or not gate.fresh
            or not gate.revision
            or gate.fingerprint != getattr(merchant, "fingerprint", None)
        ):
            raise APIError(409, "READINESS_REQUIRED")
        now = await db.scalar(select(func.clock_timestamp()))
        item = await db.get(Withdrawal, wid, with_for_update=True)
        job = await db.get(TransferJob, wid, with_for_update=True)
        if (
            not item
            or not job
            or item.version != version
            or item.status != "processing"
            or job.state != "blocked"
            or job.block_reason != "REAPPROVAL_REQUIRED"
            or job.attempts
            or job.bill_no
            or job.package
            or not merchant.transfer
            or (job.merchant, job.app_id) != (merchant.wx.merchant_id, merchant.wx.app_id)
        ):
            raise APIError(409, "NOT_REASSIGNABLE")
        from .evidence import conflict

        if await conflict(db, wid):
            raise APIError(409, "NOT_REASSIGNABLE")
        await require_consistent(db, item)
        actor = await db.get(User, identity.user_id)
        first = (
            await db.scalar(
                select(User).where(User.id == job.replacement).with_for_update(read=True)
            )
            if job.replacement
            else None
        )
        if (
            job.replacement_epoch != gate.epoch
            or job.replacement_fingerprint != gate.fingerprint
            or not job.replacement_at
            or (now - job.replacement_at).total_seconds() >= 900
            or not first
            or not first.is_active
            or first.role != UserRole.ADMIN
            or await approval_version(db, first) != job.replacement_version
        ):
            job.replacement_epoch, job.replacement_fingerprint, job.replacement_at = (
                gate.epoch,
                gate.fingerprint,
                now,
            )
            job.replacement = actor.id
            job.replacement_version = await approval_version(db, actor)
            db.add(
                OperatorAudit(
                    operation="transfer.reapprove",
                    actor_id=actor.id,
                    target=wid,
                    reason=reason,
                    status=202,
                )
            )
            return {"completed": False}
        if actor.id in (first.id, item.claimed_by, item.user_id):
            raise APIError(409, "SECOND_REVIEWER_REQUIRED")
        prior = item.claimed_by
        item.claimed_by = item.reviewed_by = actor.id
        item.version += 1
        item.updated_at = func.now()
        db.add(
            WithdrawalAction(
                withdrawal_id=wid,
                actor_id=actor.id,
                previous_claimant_id=prior,
                action="takeover",
                from_status="processing",
                to_status="processing",
                version=item.version,
                reference="unsent-" + str(wid),
                reason=reason,
            )
        )
        await record(db, item, first.id, actor.id, merchant, item.version)
        job.replacement_epoch = job.replacement_fingerprint = job.replacement_at = None
        job.state = "queued"
        job.next_check = job.updated_at = func.now()
        job.block_reason = job.replacement = job.replacement_version = None
        db.add(
            OperatorAudit(operation="transfer.reassign", actor_id=actor.id, target=wid, status=200)
        )
        return {"completed": True}
