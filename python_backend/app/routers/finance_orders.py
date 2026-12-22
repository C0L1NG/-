import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ..commission import process_order_commission
from ..domains.orders.service import CreateOrder, create_order_record
from ..errors import APIError
from ..money_json import FinancialRoute, decimal_json
from ..payments import (
    PaymentNotice,
    accept_payment_notice,
    verify_merchant_signature,
)
from ..schemas import (
    CommissionResult,
    OrderCreated,
)
from ..security import Identity, current_admin_identity

router = APIRouter(route_class=FinancialRoute, tags=["financial lifecycle"])


class OrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    orderNo: str = Field(min_length=1, max_length=64)
    customerId: str = Field(min_length=1, max_length=128)
    promoterId: uuid.UUID
    totalAmount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    profitAmount: Decimal = Field(ge=0, max_digits=18, decimal_places=2)


@router.post("/api/admin/orders", status_code=201, response_model=OrderCreated)
async def create_order(
    body: OrderBody, request: Request, _admin: Identity = Depends(current_admin_identity)
):
    if getattr(request.app.state, "merchant", None):
        from ..wechat_pay import identifier

        try:
            identifier(body.orderNo)
        except ValueError:
            raise APIError(400, "INVALID_MERCHANT_ORDER_NUMBER") from None
    return await create_order_record(
        CreateOrder(
            body.orderNo, body.customerId, body.promoterId, body.totalAmount, body.profitAmount
        ),
        _admin,
        request.app.state.session_factory,
    )


async def read_notice(request):
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > 16_384:
            raise APIError(413, "PAYLOAD_TOO_LARGE")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/api/payments/wechat/notify", status_code=204, response_class=Response)
async def wechat_notify(request: Request):
    channel = request.app.state.wechat_pay
    if channel is None:
        raise APIError(501, "PAYMENT_CHANNEL_NOT_CONFIGURED")
    await channel.receive(
        request.headers, await read_notice(request), request.app.state.session_factory
    )
    return Response(status_code=204)


@router.post(
    "/api/payments/webhook", response_model=CommissionResult, response_model_exclude_unset=True
)
async def payment_webhook(
    request: Request, x_payment_timestamp: str = Header(""), x_payment_signature: str = Header("")
):
    raw = await read_notice(request)
    verify_merchant_signature(
        request.app.state.settings.payment_webhook_secret,
        raw,
        x_payment_timestamp,
        x_payment_signature,
    )
    try:
        notice = PaymentNotice.model_validate(decimal_json(raw))
    except ValueError as exc:
        raise APIError(400, "INVALID_PAYMENT_NOTICE") from exc
    return await accept_payment_notice(notice, request.app.state.session_factory)


@router.post(
    "/api/admin/orders/{order_id}/settle",
    response_model=CommissionResult,
    response_model_exclude_unset=True,
)
async def retry_settlement(
    order_id: uuid.UUID, request: Request, _admin: Identity = Depends(current_admin_identity)
):
    try:
        return await process_order_commission(
            str(order_id), request.app.state.session_factory, identity=_admin
        )
    except ValueError as exc:
        raise APIError(409, "ORDER_CANNOT_SETTLE", str(exc)) from exc
