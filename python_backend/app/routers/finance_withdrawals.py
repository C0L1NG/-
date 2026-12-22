import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from ..commission import money
from ..db import get_session
from ..domains.withdrawal.eligibility import destination_block, wallet_block
from ..domains.withdrawal.evidence import inspect_evidence
from ..errors import APIError
from ..models import (
    CommissionRole,
    PayoutAccount,
    PayoutReview,
    PlatformWallet,
    TransferJob,
    User,
    UserRole,
    Wallet,
    Withdrawal,
    WithdrawalAction,
    WithdrawalEvidence,
)
from ..money_json import FinancialRoute
from ..periods import period_range
from ..presentation import iso_utc
from ..queries.agent_metrics import income_totals
from ..schemas import (
    AgentWithdrawalEligibility,
    PayoutDetails,
    PayoutReviewDetails,
    WithdrawalData,
    WithdrawalEligibility,
    WithdrawalIntentData,
    WithdrawalPage,
)
from ..security import (
    Identity,
    current_admin_id,
    current_admin_identity,
    current_agent_id,
    current_agent_identity,
    verify_write_identity,
)
from ..withdrawals import (
    release_destination,
    request_withdrawal,
    review_withdrawal,
    take_over_withdrawal,
)

router = APIRouter(route_class=FinancialRoute, tags=["financial lifecycle"])


class WithdrawalBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    accountId: uuid.UUID
    idempotencyKey: str = Field(min_length=8, max_length=80)


def withdrawal_json(item: Withdrawal, display_name: str | None = None):
    return {
        "id": str(item.id),
        "amount": money(item.amount),
        "status": item.status,
        "userId": str(item.user_id),
        "userName": display_name,
        "accountScope": item.account_scope,
        "createdAt": iso_utc(item.created_at),
        "payoutReference": item.payout_reference,
        "claimedBy": str(item.claimed_by) if item.claimed_by else None,
        "version": item.version,
        "rejectionReason": item.rejection_reason,
        "failureReference": item.failure_reference,
    }


@router.post("/api/agent/withdrawals", status_code=201, response_model=WithdrawalData)
async def agent_withdrawal(
    body: WithdrawalBody, request: Request, owner: Identity = Depends(current_agent_identity)
):
    return withdrawal_json(
        await request_withdrawal(
            owner.user_id,
            "agent",
            body.amount,
            body.accountId,
            body.idempotencyKey,
            request.app.state.session_factory,
            identity=owner,
        )
    )


@router.post("/api/admin/withdrawals", status_code=201, response_model=WithdrawalData)
async def platform_withdrawal(
    body: WithdrawalBody, request: Request, owner: Identity = Depends(current_admin_identity)
):
    return withdrawal_json(
        await request_withdrawal(
            owner.user_id,
            "platform",
            body.amount,
            body.accountId,
            body.idempotencyKey,
            request.app.state.session_factory,
            identity=owner,
        )
    )


def withdrawal_owner(owner, scope):
    return (Withdrawal.user_id == owner, Withdrawal.account_scope == scope)


@router.get("/api/agent/withdrawals", response_model=WithdrawalPage)
async def own_withdrawals(
    page: int = Query(1, ge=1, le=10_000),
    pageSize: int = Query(20, ge=1, le=100),
    owner: uuid.UUID = Depends(current_agent_id),
    session=Depends(get_session),
):
    owned = withdrawal_owner(owner, "agent")
    total = await session.scalar(select(func.count()).select_from(Withdrawal).where(*owned))
    items = (
        await session.scalars(
            select(Withdrawal)
            .where(*owned)
            .order_by(Withdrawal.created_at.desc(), Withdrawal.id.desc())
            .offset((page - 1) * pageSize)
            .limit(pageSize)
        )
    ).all()
    return {
        "items": [withdrawal_json(item) for item in items],
        "total": total,
        "page": page,
        "pageSize": pageSize,
    }


async def lookup_withdrawal_intent(owner, scope, key, session):
    item = await session.scalar(
        select(Withdrawal).where(
            *withdrawal_owner(owner, scope),
            Withdrawal.idempotency_key == key,
        )
    )
    if item is None:
        raise APIError(404, "WITHDRAWAL_INTENT_NOT_FOUND")
    return {**withdrawal_json(item), "accountId": str(item.account_id)}


@router.get("/api/agent/withdrawal-intents", response_model=WithdrawalIntentData)
async def agent_withdrawal_by_key(
    key: str = Query(min_length=8, max_length=80),
    owner: uuid.UUID = Depends(current_agent_id),
    session=Depends(get_session),
):
    return await lookup_withdrawal_intent(owner, "agent", key, session)


@router.get("/api/admin/withdrawal-intents", response_model=WithdrawalIntentData)
async def admin_withdrawal_by_key(
    key: str = Query(min_length=8, max_length=80),
    owner: uuid.UUID = Depends(current_admin_id),
    session=Depends(get_session),
):
    return await lookup_withdrawal_intent(owner, "platform", key, session)


@router.get("/api/agent/withdrawal-intents/{key}", response_model=WithdrawalIntentData)
async def agent_withdrawal_intent(
    key: str, owner: uuid.UUID = Depends(current_agent_id), session=Depends(get_session)
):
    return await lookup_withdrawal_intent(owner, "agent", key, session)


@router.get("/api/admin/withdrawal-intents/{key}", response_model=WithdrawalIntentData)
async def admin_withdrawal_intent(
    key: str, owner: uuid.UUID = Depends(current_admin_id), session=Depends(get_session)
):
    return await lookup_withdrawal_intent(owner, "platform", key, session)


@router.get("/api/admin/withdrawals", response_model=WithdrawalPage)
async def all_withdrawals(
    page: int = Query(1, ge=1, le=10_000),
    pageSize: int = Query(20, ge=1, le=100),
    status: Literal["pending", "processing", "paid", "rejected"] | None = None,
    _admin: uuid.UUID = Depends(current_admin_id),
    session=Depends(get_session),
):
    filters = [Withdrawal.status == status] if status else []
    total = await session.scalar(select(func.count()).select_from(Withdrawal).where(*filters))
    items = (
        await session.execute(
            select(Withdrawal, User.display_name)
            .join(User, User.id == Withdrawal.user_id)
            .where(*filters)
            .order_by(Withdrawal.created_at.desc(), Withdrawal.id.desc())
            .offset((page - 1) * pageSize)
            .limit(pageSize)
        )
    ).all()
    return {
        "items": [withdrawal_json(item, name or "未命名账户") for item, name in items],
        "total": total,
        "page": page,
        "pageSize": pageSize,
    }


class ReviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal["start", "confirm", "reject"]
    transferReference: str | None = Field(None, min_length=8, max_length=128)
    rejectionReason: str | None = Field(None, min_length=1, max_length=256)
    failureReference: str | None = Field(None, min_length=8, max_length=128)
    expectedVersion: int | None = Field(None, ge=0)


@router.post("/api/admin/withdrawals/{withdrawal_id}/review", response_model=WithdrawalData)
async def withdrawal_review(
    withdrawal_id: uuid.UUID,
    body: ReviewBody,
    request: Request,
    admin: Identity = Depends(current_admin_identity),
):
    return withdrawal_json(
        await review_withdrawal(
            withdrawal_id,
            admin.user_id,
            body.action,
            body.transferReference,
            request.app.state.session_factory,
            protected=request.app.state.settings.protected,
            merchant=request.app.state.merchant,
            confirm_automatic=request.headers.get("X-Confirm-Automatic") == "yes",
            reason=body.rejectionReason,
            failure_reference=body.failureReference,
            expected_version=body.expectedVersion,
            identity=admin,
        )
    )


class TakeoverBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expectedVersion: int = Field(ge=0)
    channelCheck: str = Field(min_length=8, max_length=128)
    reason: str = Field(min_length=1, max_length=256)


@router.post("/api/admin/withdrawals/{withdrawal_id}/takeover", response_model=WithdrawalData)
async def withdrawal_takeover(
    withdrawal_id: uuid.UUID,
    body: TakeoverBody,
    request: Request,
    admin: Identity = Depends(current_admin_identity),
):
    return withdrawal_json(
        await take_over_withdrawal(
            withdrawal_id,
            admin,
            body.expectedVersion,
            body.channelCheck,
            body.reason,
            request.app.state.session_factory,
        )
    )


async def withdrawal_eligibility(session, owner, scope, response):
    if scope == "agent":
        wallet = await session.scalar(select(Wallet).where(Wallet.user_id == owner))
    else:
        wallet = await session.get(PlatformWallet, "platform")
    if wallet is None:
        raise APIError(409, "WALLET_NOT_FOUND")
    reason = await destination_block(session, owner, scope)
    if reason is None:
        reason = await wallet_block(session, owner, scope, wallet)
    response.headers["X-Account-ID"] = str(owner)
    return {
        "balance": money(wallet.balance),
        "frozenBalance": money(wallet.frozen_balance),
        "debtBalance": money(wallet.debt_balance),
        "totalEarned": money(wallet.total_earned),
        "blockReason": reason,
    }


@router.get("/api/agent/withdrawal-eligibility", response_model=AgentWithdrawalEligibility)
async def agent_eligibility(
    response: Response, owner: uuid.UUID = Depends(current_agent_id), session=Depends(get_session)
):
    result = await withdrawal_eligibility(session, owner, "agent", response)
    totals = await income_totals(session, owner, period_range("day"))
    result["todayNetEarnings"] = money(
        totals[CommissionRole.PROMOTER] + totals[CommissionRole.PARENT]
    )
    return result


@router.get("/api/admin/withdrawal-eligibility", response_model=WithdrawalEligibility)
async def admin_eligibility(
    response: Response, owner: uuid.UUID = Depends(current_admin_id), session=Depends(get_session)
):
    return await withdrawal_eligibility(session, owner, "platform", response)


@router.get(
    "/api/admin/withdrawals/{withdrawal_id}/payout-review-details",
    response_model=PayoutReviewDetails,
    response_model_exclude_unset=True,
)
@router.get(
    "/api/admin/withdrawals/{withdrawal_id}/payout-details",
    response_model=PayoutDetails,
    response_model_exclude_unset=True,
)
async def payout_details(
    withdrawal_id: uuid.UUID,
    request: Request,
    admin: uuid.UUID = Depends(current_admin_id),
    session=Depends(get_session),
):
    item = await session.get(Withdrawal, withdrawal_id)
    if not item:
        raise APIError(404, "WITHDRAWAL_NOT_FOUND")
    account = await session.get(PayoutAccount, item.account_id)
    if not account or account.user_id != item.user_id:
        raise APIError(409, "ACCOUNT_RECONCILIATION_REQUIRED")
    owner = await session.get(User, item.user_id)
    claimant = await session.get(User, item.claimed_by) if item.claimed_by else None
    wallet = (
        await session.scalar(select(Wallet).where(Wallet.user_id == item.user_id))
        if item.account_scope == "agent"
        else await session.get(PlatformWallet, "platform")
    )
    if wallet is None:
        raise APIError(409, "WALLET_NOT_FOUND")
    history = (
        await session.execute(
            select(WithdrawalAction, User.display_name)
            .join(User, User.id == WithdrawalAction.actor_id)
            .where(WithdrawalAction.withdrawal_id == item.id)
            .order_by(WithdrawalAction.version)
        )
    ).all()
    review_details = request.url.path.endswith("/payout-review-details")
    in_flight = item.status in {"pending", "processing"}
    valid, matched, legacy = await inspect_evidence(session, item, [entry for entry, _ in history])
    consistent = valid and matched
    block_reason = None
    if not consistent:
        block_reason = "ACCOUNT_RECONCILIATION_REQUIRED"
    elif in_flight:
        block_reason = await destination_block(session, item.user_id, item.account_scope, item.id)
        if block_reason is None:
            block_reason = await wallet_block(
                session, item.user_id, item.account_scope, wallet, item
            )
    review = await session.get(PayoutReview, item.id)
    protected = request.app.state.settings.protected
    from ..domains.transfer.gate import state

    job = await session.get(TransferJob, item.id)
    permitted = admin != item.user_id and (not review or review.reviewer_id != admin)
    can_record = not job and consistent and item.status == "processing" and item.claimed_by == admin
    can_reject = (consistent and item.status == "pending") or can_record
    return {
        "ownerName": owner.display_name or "未命名账户",
        "claimedBy": str(item.claimed_by) if item.claimed_by else None,
        "claimantName": (claimant.display_name or "管理员") if claimant else None,
        "canReview": can_reject,
        "version": item.version,
        "debtBalance": money(wallet.debt_balance),
        "frozenBalance": money(wallet.frozen_balance),
        "payoutBlocked": block_reason is not None,
        **(
            {
                "canStart": item.status == "pending"
                and block_reason is None
                and (not protected or bool(review and permitted)),
                "canApprove": bool(
                    protected
                    and permitted
                    and not review
                    and item.status == "pending"
                    and not block_reason
                ),
                "reviewedOnce": bool(review),
                "automatic": bool(
                    job
                    or (
                        item.status == "pending"
                        and protected
                        and request.app.state.merchant
                        and request.app.state.merchant.transfer
                        and item.account_scope == "agent"
                        and account.provider == "wechat"
                    )
                ),
                "transferState": job.state if job else None,
                "approvalEpoch": str((await state(session)).epoch) if job else None,
                "transferBlock": job.block_reason if job else None,
                "canRecordOutcome": can_record,
                "canReject": can_reject,
                "canAddEvidence": not consistent,
                "legacyRecord": legacy and not history,
                "historyMismatch": not valid,
                "movementMismatch": not matched,
                "channelEvidence": [
                    {
                        "channelReference": row.channel_reference,
                        "reason": row.reason,
                        "actorId": str(row.actor_id),
                        "createdAt": iso_utc(row.created_at),
                    }
                    for row in await session.scalars(
                        select(WithdrawalEvidence)
                        .where(WithdrawalEvidence.withdrawal_id == item.id)
                        .order_by(WithdrawalEvidence.created_at)
                    )
                ],
                "payoutReference": item.payout_reference,
                "failureReference": item.failure_reference,
                "rejectionReason": item.rejection_reason,
                "canTakeOver": not job
                and (not review or permitted)
                and consistent
                and item.status == "processing"
                and claimant is not None
                and (not claimant.is_active or claimant.role != UserRole.ADMIN),
                "payoutBlockReason": block_reason,
            }
            if review_details
            else {}
        ),
        "history": [
            {
                "actorId": str(entry.actor_id),
                "actorName": name or "管理员",
                **(
                    {"previousClaimantId": str(entry.previous_claimant_id)}
                    if review_details and entry.previous_claimant_id
                    else {}
                ),
                "action": entry.action,
                "fromStatus": entry.from_status,
                "toStatus": entry.to_status,
                "version": entry.version,
                "reference": entry.reference,
                "reason": entry.reason,
                "createdAt": iso_utc(entry.created_at),
            }
            for entry, name in history
        ],
        "withdrawalId": str(item.id),
        "amount": money(item.amount),
        "provider": account.provider,
        "accountReference": "••••" + account.account_reference[-4:],
        "accountLabel": account.label,
        "verified": account.verified,
        "status": item.status,
    }


class DestinationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expectedVersion: int = Field(ge=0, strict=True)


class DestinationResponse(BaseModel):
    withdrawalId: str
    version: int
    accountReference: str


@router.post(
    "/api/admin/withdrawals/{withdrawal_id}/destination", response_model=DestinationResponse
)
async def payout_destination(
    withdrawal_id: uuid.UUID,
    body: DestinationRequest,
    request: Request,
    response: Response,
    admin: Identity = Depends(current_admin_identity),
):
    response.headers["Cache-Control"] = "private, no-store"
    return await release_destination(
        withdrawal_id, body.expectedVersion, admin, request.app.state.session_factory
    )


class EvidenceBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    channelReference: str = Field(min_length=8, max_length=128)
    reason: str = Field(min_length=1, max_length=256)


@router.post("/api/admin/withdrawals/{withdrawal_id}/evidence")
async def record_evidence(
    withdrawal_id: uuid.UUID,
    body: EvidenceBody,
    request: Request,
    admin: Identity = Depends(current_admin_identity),
) -> dict[str, str]:
    """Archive an observation; never infer success, release funds or initiate a transfer."""
    async with request.app.state.session_factory.begin() as session:
        await verify_write_identity(session, admin)
        item = await session.get(Withdrawal, withdrawal_id, with_for_update=True)
        if not item:
            raise APIError(404, "WITHDRAWAL_NOT_FOUND")
        existing = await session.scalar(
            select(WithdrawalEvidence).where(
                WithdrawalEvidence.withdrawal_id == item.id,
                WithdrawalEvidence.channel_reference == body.channelReference,
            )
        )
        if existing:
            if (existing.actor_id, existing.reason) != (admin.user_id, body.reason):
                raise APIError(409, "EVIDENCE_CONFLICT")
            return {"id": str(existing.id)}
        valid, matched, _ = await inspect_evidence(session, item)
        if valid and matched:
            raise APIError(409, "WITHDRAWAL_VERSION_CONFLICT")
        evidence = WithdrawalEvidence(
            withdrawal_id=item.id,
            actor_id=admin.user_id,
            channel_reference=body.channelReference,
            reason=body.reason,
            snapshot={
                **withdrawal_json(item),
                "accountId": str(item.account_id),
                "reviewedBy": str(item.reviewed_by) if item.reviewed_by else None,
                "historyMismatch": not valid,
                "movementMismatch": not matched,
            },
        )
        session.add(evidence)
        await session.flush()
        return {"id": str(evidence.id)}
