import uuid
from datetime import date
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from ..bills import compare, read_report
from ..checkout import issue, payable, prepare, reconcile_order, resolve
from ..db import get_session
from ..domains.transfer.gate import control
from ..domains.transfer.reapproval import replace_approval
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
        if (
            intent
            and not order.refund_pending
            and intent.channel_state in ("PENDING", "NOTPAY", "USERPAYING", "REVIEW")
        ):
            oid = order.id
            await db.rollback()
            try:
                result = await reconcile_order(
                    request.app.state.session_factory, merchant(request), oid
                )
                if result == "REVIEW":
                    status = "verifying"
            except (APIError, httpx.HTTPError):
                status = "verifying"
            order = await db.get(Order, oid, populate_existing=True)
            intent = await db.get(CheckoutIntent, oid, populate_existing=True)
            if order.payment_status != PaymentStatus.PENDING:
                status = order.payment_status.value
            elif (
                not intent
                or (not intent.prepay_id and intent.channel_state == "NOTPAY")
                or intent.channel_state not in ("NOTPAY", "CLOSED", "REVOKED", "PAYERROR")
            ):
                status = "verifying"
        if status == "pending" and (order.refund_pending or not payable(intent)):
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
    reportId: uuid.UUID | None = None
    history: bool = False
    resume: bool = False
    page: int = Field(1, ge=1, le=100000)
    position: int | None = None
    stage: Literal["claim", "verify"] | None = None
    note: str | None = Field(None, max_length=256)


@router.post("/api/admin/channel-bill")
async def channel_bill(
    body: BillBody,
    request: Request,
    admin=Depends(current_admin_identity),
    channel=Depends(merchant),
):
    try:
        if body.stage and (body.history or body.resume or not body.reportId):
            raise APIError(400, "REPORT_ID_REQUIRED")
        if body.history:
            async with request.app.state.session_factory() as db:
                reports = (
                    await db.execute(
                        text("""SELECT id,created_at,jsonb_array_length(differences) AS n FROM bill_reports
                  WHERE day=:day AND merchant=:m AND app_id=:a ORDER BY created_at DESC,id DESC LIMIT 21 OFFSET :skip"""),
                        dict(
                            day=body.day,
                            m=channel.wx.merchant_id,
                            a=channel.wx.app_id,
                            skip=(body.page - 1) * 20,
                        ),
                    )
                ).all()
                return dict(
                    items=[
                        dict(reportId=r.id, createdAt=r.created_at, differenceCount=r.n)
                        for r in reports[:20]
                    ],
                    more=len(reports) > 20,
                )
        if body.resume:
            async with request.app.state.session_factory() as db:
                body.reportId = await db.scalar(
                    text(
                        """SELECT id FROM bill_reports WHERE day=:day AND merchant=:m AND app_id=:a ORDER BY created_at DESC LIMIT 1"""
                    ),
                    dict(day=body.day, m=channel.wx.merchant_id, a=channel.wx.app_id),
                )
                if not body.reportId:
                    raise APIError(404, "REPORT_NOT_FOUND")
        if body.reportId:
            return await read_report(
                request.app.state.session_factory,
                channel,
                body.reportId,
                body.page,
                admin,
                body.position,
                body.stage,
                body.note,
            )
        if body.stage or body.page != 1:
            raise APIError(400, "REPORT_ID_REQUIRED")
        return await compare(request.app.state.session_factory, channel, body.day)
    except httpx.HTTPError:
        raise APIError(502, "CHANNEL_UNAVAILABLE") from None


class DispatchCommand(BaseModel):
    action: Literal["status", "pause", "approve"]
    epoch: uuid.UUID | None = None


@router.post("/api/admin/dispatch")
async def dispatch(body: DispatchCommand, request: Request, admin=Depends(current_admin_identity)):
    state = request.app.state
    if body.action == "approve" and not (
        state.settings.production and state.merchant and state.merchant.transfer
    ):
        raise APIError(409, "TRANSFER_DISABLED")
    return await control(state.session_factory, admin, body.action, body.epoch)


class Replacement(Approval):
    epoch: uuid.UUID | None = None
    reason: str = Field(min_length=5, max_length=240, pattern=r"\S")


@router.post("/api/admin/withdrawals/{withdrawal_id}/reapprove")
async def reapprove(
    withdrawal_id: uuid.UUID,
    body: Replacement,
    request: Request,
    admin=Depends(current_admin_identity),
    channel=Depends(merchant),
):
    if request.app.state.settings.production and not body.epoch:
        raise APIError(409, "READINESS_REQUIRED")
    return await replace_approval(
        request.app.state.session_factory,
        admin,
        withdrawal_id,
        body.expectedVersion,
        body.reason,
        channel,
        body.epoch if request.app.state.settings.production else None,
    )
