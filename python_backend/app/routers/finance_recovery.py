import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from ..db import get_session
from ..domains import refund_cases
from ..domains.channel_conflicts import CONFLICT_CODES, channel_owner, resolve_conflict
from ..errors import APIError
from ..models import (
    Order,
    PaymentInbox,
    PayoutAccount,
    ReconciliationCase,
    RefundResolution,
    User,
    Withdrawal,
)
from ..order_events import pending_refunds
from ..payments import (
    process_payment_inbox,
    replay_receipt,
)
from ..payout_accounts import pending_accounts_filter
from ..presentation import iso_utc
from ..schemas import (
    CommissionResult,
    OperationsSummary,
    PaymentInboxPage,
)
from ..security import Identity, current_admin_id, current_admin_identity

router = APIRouter(tags=["financial lifecycle"])


@router.get("/api/admin/payment-events", response_model=PaymentInboxPage)
async def payment_events(
    page: int = Query(1, ge=1, le=10_000),
    pageSize: int = Query(20, ge=1, le=100),
    status: Literal["pending", "failed", "processed"] | None = None,
    _admin: uuid.UUID = Depends(current_admin_id),
    session=Depends(get_session),
):
    filters = [PaymentInbox.status == status] if status else []
    total = await session.scalar(select(func.count()).select_from(PaymentInbox).where(*filters))
    items = (
        await session.scalars(
            select(PaymentInbox)
            .where(*filters)
            .order_by(PaymentInbox.created_at.desc(), PaymentInbox.id.desc())
            .offset((page - 1) * pageSize)
            .limit(pageSize)
        )
    ).all()
    return {
        "total": total,
        "page": page,
        "pageSize": pageSize,
        "items": [
            {
                "id": str(item.id),
                "provider": item.provider,
                "eventId": item.event_id,
                "orderId": item.payload["orderId"],
                "eventType": item.payload["type"],
                "status": item.status,
                "attempts": item.attempts,
                "lastError": item.last_error,
                "nextAttemptAt": iso_utc(item.next_attempt_at),
                "createdAt": iso_utc(item.created_at),
            }
            for item in items
        ],
    }


@router.get("/api/admin/operations-summary", response_model=OperationsSummary)
async def operations_summary(
    _admin: uuid.UUID = Depends(current_admin_id), session=Depends(get_session)
):
    withdrawal_counts = dict(
        (
            await session.execute(
                select(Withdrawal.status, func.count()).group_by(Withdrawal.status)
            )
        ).all()
    )
    payment_counts = dict(
        (
            await session.execute(
                select(PaymentInbox.status, func.count()).group_by(PaymentInbox.status)
            )
        ).all()
    )
    unverified = await session.scalar(
        select(func.count()).select_from(PayoutAccount).where(pending_accounts_filter())
    )
    return {
        "pendingWithdrawals": withdrawal_counts.get("pending", 0),
        "processingWithdrawals": withdrawal_counts.get("processing", 0),
        "failedPaymentEvents": payment_counts.get("failed", 0),
        "pendingPaymentEvents": payment_counts.get("pending", 0),
        "unverifiedAccounts": unverified or 0,
    }


@router.post(
    "/api/admin/payment-events/{event_id}/retry",
    response_model=CommissionResult,
    response_model_exclude_unset=True,
)
async def retry_payment_event(
    event_id: uuid.UUID, request: Request, _admin: Identity = Depends(current_admin_identity)
):
    return await process_payment_inbox(event_id, request.app.state.session_factory, identity=_admin)


@router.get("/api/admin/payment-events/{event_id}/resolution")
async def channel_review(
    event_id: uuid.UUID, _admin: uuid.UUID = Depends(current_admin_id), session=Depends(get_session)
):
    event = await session.get(PaymentInbox, event_id)
    if not event:
        raise APIError(404, "PAYMENT_INBOX_NOT_FOUND")
    resolution = await session.get(RefundResolution, event_id)
    if not resolution and event.last_error not in CONFLICT_CODES:
        raise APIError(404, "NO_REFUND_CONFLICT")
    extra = {}
    if event.last_error == refund_cases.MULTIPLE:
        owner = uuid.UUID(event.payload["orderId"])
        extra = refund_cases.evidence(
            await pending_refunds(session, await session.get(Order, owner))
        )
    else:
        owner = resolution.owning_order_id if resolution else await channel_owner(session, event)
    if not owner:
        raise APIError(409, "REFUND_REVIEW_REQUIRED")
    case = await session.scalar(
        select(ReconciliationCase).where(ReconciliationCase.inbox_id == event_id)
    )
    handler = (
        await session.get(User, case.acknowledged_by) if case and case.acknowledged_by else None
    )
    end = (
        resolution.created_at
        if resolution
        else await session.scalar(select(func.clock_timestamp()))
    )
    return {
        **extra,
        "caseId": case.id if case else None,
        "canResolve": bool(
            case and case.status == "acknowledged" and case.acknowledged_by == _admin
        ),
        "canClaim": bool(
            case
            and case.status != "resolved"
            and (not handler or not handler.is_active or handler.role.value != "admin")
        ),
        "handler": (handler.display_name or str(handler.id)) if handler else None,
        "elapsedMinutes": str(max(0, int((end - event.created_at).total_seconds() // 60))),
        "owningOrderId": str(owner),
        "transactionId": event.payload["transactionId"],
        "actorId": str(resolution.actor_id) if resolution else None,
        "channelReference": resolution.channel_reference if resolution else None,
        "reason": resolution.reason if resolution else None,
        "createdAt": iso_utc(resolution.created_at) if resolution else None,
    }


class ResolutionBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    channelReference: str = Field(min_length=8, max_length=128)
    reason: str = Field(min_length=1, max_length=256)
    validRefund: str | None = Field(default=None, pattern=r"^(none|[a-f0-9-]{36})$")
    expectedVersion: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


@router.post("/api/admin/payment-events/{event_id}/resolve")
async def resolve_channel_conflict(
    event_id: uuid.UUID,
    body: ResolutionBody,
    request: Request,
    admin: Identity = Depends(current_admin_identity),
) -> dict[str, str]:
    if body.validRefund is not None or body.expectedVersion is not None:
        owner = await refund_cases.decide(
            request.app.state.session_factory, admin, event_id, body, replay_receipt
        )
        return {"owningOrderId": owner}
    owner = await resolve_conflict(
        request.app.state.session_factory, admin, event_id, body.channelReference, body.reason
    )
    return {"owningOrderId": owner}
