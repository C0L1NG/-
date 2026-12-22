"""Reserve exactly one dispatch. Network I/O always occurs after the DB commit."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from .domains.transfer import gate
from .domains.withdrawal.eligibility import destination_block, wallet_block
from .domains.withdrawal.evidence import require_consistent
from .errors import APIError
from .models import (
    OperatorAudit,
    PayoutAccount,
    PayoutReview,
    TransferJob,
    User,
    UserRole,
    Withdrawal,
)
from .wallets import lock_account
from .wechat_pay import identifier
from .withdrawals import review_withdrawal

PATH = "/v3/fund-app/mch-transfer/transfer-bills"


async def eligible(db, item, dest, merchant):
    if await destination_block(db, item.user_id, "agent", item.id, lock=True):
        return False
    user = await db.get(User, item.user_id)
    if (
        not user.is_active
        or not dest
        or not dest.verified
        or dest.status not in ("active", "retired")
        or dest.provider != "wechat"
        or dest.user_id != item.user_id
        or dest.account_scope != "agent"
        or user.wechat_open_id != dest.account_reference
        or item.amount * 100 > merchant.transfer["max_fen"]
    ):
        return False
    wallet = await lock_account(db, item.user_id)
    await require_consistent(db, item)
    return not await wallet_block(db, item.user_id, "agent", wallet, item)


async def advance_transfer(factory, merchant):
    async with factory.begin() as db:
        item = await db.scalar(
            select(Withdrawal)
            .join(TransferJob, TransferJob.withdrawal_id == Withdrawal.id)
            .where(
                TransferJob.next_check <= func.now(),
                TransferJob.state != "success",
                TransferJob.state != "failed",
            )
            .order_by(TransferJob.next_check)
            .limit(1)
            .with_for_update(of=Withdrawal, skip_locked=True)
        )
        if not item:
            return False
        job = await db.get(TransferJob, item.id, with_for_update=True)
        if not job or job.state in ("success", "failed"):
            return True
        now = datetime.now(timezone.utc)
        job.next_check = now + timedelta(seconds=min(300, 20 + job.attempts * 5))
        if (job.merchant, job.app_id) != (merchant.wx.merchant_id, merchant.wx.app_id):
            job.block_reason = "MERCHANT_MISMATCH"
            return True
        dest = await db.get(PayoutAccount, item.account_id, with_for_update={"read": True})
        if item.status != "processing" or item.account_scope != "agent":
            raise APIError(409, "TRANSFER_STATE_CHANGED")
        from .domains.transfer.evidence import conflict

        if await conflict(db, item.id):
            job.block_reason = "EVIDENCE_CONFLICT"
            return True
        dispatch = job.state in ("queued", "blocked")
        if dispatch:
            job.state = "blocked"
            if job.block_reason == "REAPPROVAL_REQUIRED":
                return True
            original = await db.get(PayoutReview, item.id)
            proof = await gate.instruction(db, item.id)
            if (
                not original
                or not proof
                or proof.version != item.version
                or (proof.amount, proof.account_id, proof.merchant, proof.app_id, proof.claimant)
                != (item.amount, item.account_id, job.merchant, job.app_id, item.claimed_by)
                or not proof.reviewer
                or proof.reviewer == proof.claimant
                or (
                    proof.version == 1
                    and (original.reviewer_id != proof.reviewer or original.version != 0)
                )
            ):
                job.block_reason = "EVIDENCE_CONFLICT"
                return True
            ids = await db.execute(
                select(User.id, User.__table__.c.approval_version)
                .where(
                    User.id.in_([proof.claimant, proof.reviewer]),
                    User.is_active.is_(True),
                    User.role == UserRole.ADMIN,
                )
                .order_by(User.id)
                .with_for_update(read=True)
            )
            current = await gate.state(db, " FOR SHARE")
            if (
                dict(ids.all())
                != {proof.reviewer: proof.reviewer_version, proof.claimant: proof.claimant_version}
                or proof.epoch != current.epoch
                or proof.fingerprint != current.fingerprint
            ):
                job.block_reason = "REAPPROVAL_REQUIRED"
                return True
            if not await gate.permitted(db, merchant, current):
                job.block_reason = "GATE_CLOSED"
                return True
            if not await eligible(db, item, dest, merchant):
                job.block_reason = "ACCOUNT_HELD"
                return True
            job.block_reason = None
            job.state = "unknown"
            db.add(
                OperatorAudit(
                    actor_id=item.claimed_by,
                    operation="transfer.dispatch",
                    target=item.id,
                    status=202,
                )
            )
        job.attempts += 1
        attempt = job.attempts
        job.updated_at = now
        key = item.id.hex
        amount = int(item.amount * 100)
        recipient = dest.account_reference
    if dispatch:
        cfg = merchant.transfer
        data = await merchant.call(
            PATH,
            dict(
                appid=job.app_id,
                out_bill_no=key,
                transfer_scene_id=cfg["scene_id"],
                openid=recipient,
                transfer_amount=amount,
                transfer_remark="佣金结算",
                transfer_scene_report_infos=cfg["report"],
            ),
        )
    else:
        data = await merchant.call(PATH + "/out-bill-no/" + key)
    if data.get("out_bill_no") != key:
        raise APIError(409, "TRANSFER_ORDER_MISMATCH")
    try:
        bill = identifier(data.get("transfer_bill_no"), 64)
    except ValueError:
        raise APIError(502, "INVALID_TRANSFER_BILL") from None
    if job.bill_no and job.bill_no != bill:
        raise APIError(409, "TRANSFER_BILL_MISMATCH")
    state = data.get("state")
    if not dispatch:
        if (
            data.get("mch_id") != job.merchant
            or data.get("appid") != job.app_id
            or type(data.get("transfer_amount")) is not int
            or data["transfer_amount"] != amount
            or data.get("openid") != recipient
        ):
            raise APIError(409, "TRANSFER_IDENTITY_MISMATCH")
        if state in ("SUCCESS", "FAIL", "CANCELLED"):
            success = state == "SUCCESS"
            await review_withdrawal(
                item.id,
                item.claimed_by,
                "confirm" if success else "reject",
                bill if success else None,
                factory,
                expected_version=item.version,
                channel_result=True,
                reason=None if success else "WeChat " + state,
                failure_reference=None if success else bill,
            )
            return True
    async with factory.begin() as db:
        current = await db.get(TransferJob, item.id, with_for_update=True)
        if current.attempts == attempt and current.state not in ("failed", "success"):
            current.bill_no = bill
            current.state = "waiting" if state == "WAIT_USER_CONFIRM" else "unknown"
            if state == "WAIT_USER_CONFIRM":
                package = data.get("package_info") or current.package
                if isinstance(package, str) and package.strip():
                    current.package = package
                else:
                    current.state = "unknown"
                    current.package = None
            else:
                current.package = None
            if dispatch:
                current.next_check = func.now()
    return True
