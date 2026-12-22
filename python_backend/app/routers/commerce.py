import uuid
from datetime import date

import httpx
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..bills import compare
from ..checkout import issue, prepare, reconcile_order, resolve
from ..db import get_session
from ..errors import APIError
from ..models import CheckoutIntent, OperatorAudit, Order, PaymentStatus, TransferJob, Withdrawal
from ..security import (
    current_admin_identity,
    current_agent_id,
    current_agent_identity,
    verify_write_identity,
)
from ..withdrawals import review_withdrawal

router = APIRouter(tags=["commerce"])


def merchant(request: Request):
    if not request.app.state.merchant:
        raise APIError(503, "MERCHANT_NOT_CONFIGURED")
    return request.app.state.merchant


class LinkBody(BaseModel):
    orderNo: str = Field(pattern=r"^[a-zA-Z0-9_*-]{1,32}$")


class Grant(BaseModel):
    ticket: str = Field(min_length=32, max_length=1024)


class Pay(Grant):
    code: str = Field(min_length=1, max_length=128)


class Approval(BaseModel):
    expectedVersion: int = Field(ge=0, strict=True)


@router.post("/api/agent/checkout-links")
async def checkout_link(
    body: LinkBody,
    request: Request,
    user=Depends(current_agent_identity),
    channel=Depends(merchant),
):
    async with request.app.state.session_factory.begin() as db:
        await verify_write_identity(db, user)
        order = await db.scalar(
            select(Order).where(Order.order_no == body.orderNo, Order.promoter_id == user.user_id)
        )
        if not order:
            raise APIError(404, "ORDER_NOT_FOUND")
        if await db.get(CheckoutIntent, order.id):
            raise APIError(409, "CHECKOUT_ALREADY_BOUND")
        return {"ticket": issue(order, request.app.state.settings), "expiresIn": 900}


@router.post("/api/payments/checkout/status")
async def status(body: Grant, request: Request, db=Depends(get_session)):
    order = await db.get(Order, resolve(body.ticket, request.app.state.settings))
    if not order:
        raise APIError(404, "ORDER_NOT_FOUND")
    status = order.payment_status.value
    if order.payment_status == PaymentStatus.PENDING:
        intent = await db.get(CheckoutIntent, order.id)
        if intent and intent.channel_state in ("CLOSED", "REVOKED", "PAYERROR"):
            status = "failed"
    return {
        "orderNo": order.order_no,
        "amount": format(order.total_amount, ".2f"),
        "status": status,
    }


@router.post("/api/payments/checkout/prepay")
async def prepay(body: Pay, request: Request, channel=Depends(merchant)):
    state = request.app.state
    order_id = resolve(body.ticket, state.settings)
    buyer = await state.wechat.code2session(body.code)
    return await prepare(state.session_factory, channel, order_id, buyer.open_id)


@router.post("/api/admin/orders/{order_id}/channel-check")
async def check_order(
    order_id: uuid.UUID,
    request: Request,
    admin=Depends(current_admin_identity),
    channel=Depends(merchant),
):
    return {"state": await reconcile_order(request.app.state.session_factory, channel, order_id)}


@router.post("/api/admin/withdrawals/{withdrawal_id}/approve")
async def approve(
    withdrawal_id: uuid.UUID,
    body: Approval,
    request: Request,
    admin=Depends(current_admin_identity),
):
    if not request.app.state.settings.protected:
        raise APIError(409, "DUAL_REVIEW_DISABLED")
    await review_withdrawal(
        withdrawal_id,
        admin.user_id,
        "approve",
        None,
        request.app.state.session_factory,
        identity=admin,
        expected_version=body.expectedVersion,
        protected=True,
    )
    return {"approved": True}


@router.get("/api/agent/withdrawals/{withdrawal_id}/transfer")
async def transfer(
    withdrawal_id: uuid.UUID, user=Depends(current_agent_id), db=Depends(get_session)
):
    job = await db.scalar(
        select(TransferJob)
        .join(Withdrawal, Withdrawal.id == TransferJob.withdrawal_id)
        .where(
            Withdrawal.user_id == user,
            Withdrawal.account_scope == "agent",
            Withdrawal.id == withdrawal_id,
        )
    )
    if not job:
        raise APIError(404, "NO_AUTOMATIC_TRANSFER")
    return {
        "state": job.state,
        "mchId": job.merchant,
        "appId": job.app_id,
        "package": job.package if job.state == "waiting" else None,
    }


@router.get("/api/admin/operator-audit")
async def audit(
    admin=Depends(current_admin_identity),
    db=Depends(get_session),
    page: int = Query(1, ge=1, le=10000),
    riskOnly: bool = False,
):
    query = select(OperatorAudit)
    if riskOnly:
        query = query.where(OperatorAudit.code.startswith("RISK_"))
    rows = await db.scalars(
        query.order_by(OperatorAudit.created_at.desc(), OperatorAudit.id)
        .limit(50)
        .offset((page - 1) * 50)
    )
    return {
        "items": [
            {
                "actorId": row.actor_id,
                "operation": row.operation,
                "target": row.target,
                "status": row.status,
                "code": row.code,
                "requestId": row.request_id,
                "createdAt": row.created_at,
            }
            for row in rows
        ]
    }


class BillBody(BaseModel):
    day: date


@router.post("/api/admin/channel-bill")
async def channel_bill(
    body: BillBody,
    request: Request,
    admin=Depends(current_admin_identity),
    channel=Depends(merchant),
):
    try:
        return await compare(request.app.state.session_factory, channel, body.day)
    except httpx.HTTPError:
        raise APIError(502, "CHANNEL_UNAVAILABLE") from None
