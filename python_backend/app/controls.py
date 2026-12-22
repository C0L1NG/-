"""Operator authentication and risk controls; never log credentials or buyer data."""

import hmac
import json
import re
import time
import uuid
from datetime import datetime, timedelta, timezone

import pyotp
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert

from .errors import APIError
from .models import AdminCounter, OperatorAudit, Order, PaymentStatus, PayoutControl, Withdrawal


def mfa_keys(raw):
    try:
        keys = json.loads(raw) if raw else {}
        if (
            not isinstance(keys, dict)
            or any(
                str(uuid.UUID(k)) != k or not re.fullmatch("[A-Z2-7]{32}", v)
                for k, v in keys.items()
            )
            or len(set(keys.values())) != len(keys)
        ):
            raise ValueError
        return keys
    except (TypeError, ValueError, AttributeError):
        raise ValueError("Invalid admin MFA key map") from None


def stamp(request, user_id):
    keys = getattr(request.app.state, "mfa", {})
    if not keys:
        return ""
    key = keys.get(str(user_id))
    if not key:
        raise APIError(401, "ADMIN_MFA_NOT_ENROLLED")
    return hmac.digest(
        request.app.state.settings.jwt_secret.encode(), f"admin:{user_id}:{key}".encode(), "sha256"
    ).hex()


async def authenticate_admin(request, session, user):
    request.state.actor = user.id
    if not request.app.state.mfa:
        return
    stamp(request, user.id)
    code = request.headers.get("x-admin-otp", "")
    totp = pyotp.TOTP(request.app.state.mfa[str(user.id)])
    now = int(time.time()) // 30
    step = (
        next(
            (i for i in (now, now - 1, now + 1) if hmac.compare_digest(totp.at(i * 30), code)), None
        )
        if re.fullmatch("[0-9]{6}", code)
        else None
    )
    if step is None:
        raise APIError(401, "ADMIN_OTP_REQUIRED")
    counter = insert(AdminCounter).values(user_id=user.id, last_step=step)
    changed = await session.scalar(
        counter.on_conflict_do_update(
            index_elements=[AdminCounter.user_id],
            set_={"last_step": step},
            where=AdminCounter.last_step < step,
        ).returning(AdminCounter.last_step)
    )
    if changed is None:
        raise APIError(401, "ADMIN_OTP_REPLAYED")
    session.add(OperatorAudit(actor_id=user.id, operation="mfa.accepted", status=200))
    await session.flush()


async def audit_request(request, status, request_id):
    path = request.url.path
    if not (
        path.startswith("/api/admin/")
        or path
        in (
            "/api/auth/admin/login",
            "/api/auth/wechat/admin-login",
            "/api/auth/admin/web-ticket",
            "/api/auth/admin/logout",
        )
        or (path == "/api/auth/web/exchange" and getattr(request.state, "actor", None))
        or getattr(request.state, "risk", False)
    ):
        return
    route = request.scope.get("route")
    target = None
    for value in request.path_params.values():
        try:
            target = uuid.UUID(str(value))
            break
        except ValueError:
            continue
    async with request.app.state.session_factory() as db, db.begin():
        db.add(
            OperatorAudit(
                actor_id=getattr(request.state, "actor", None),
                operation=getattr(route, "name", "denied"),
                status=status,
                code=getattr(request.state, "code", None),
                target=target,
                request_id=request_id,
            )
        )


async def risk_check(session, agent, customer=None, amount=None):
    """Serialize per agent and customer. Check before new business, never discard real payments."""
    keys = [f"agent:{agent}"]
    if customer:
        keys.append(f"customer:{customer}")
    for key in keys:
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), {"key": "risk:" + key}
        )
    now = datetime.now(timezone.utc)
    control = await session.get(PayoutControl, agent)
    if control and control.paused:
        raise APIError(409, "RISK_AGENT_PAUSED")
    if customer:
        if customer.strip().lower() == str(agent):
            raise APIError(409, "RISK_SELF_ORDER")
        for where, limit in ((Order.customer_id == customer, 5), (Order.promoter_id == agent, 60)):
            if (
                await session.scalar(
                    select(func.count())
                    .select_from(Order)
                    .where(where, Order.created_at > now - timedelta(minutes=1))
                )
                >= limit
            ):
                raise APIError(429, "RISK_ORDER_VELOCITY")
    if amount is not None:
        count, total = (
            await session.execute(
                select(func.count(), func.coalesce(func.sum(Withdrawal.amount), 0)).where(
                    Withdrawal.user_id == agent,
                    Withdrawal.created_at > now - timedelta(days=1),
                    Withdrawal.status != "rejected",
                )
            )
        ).one()
        if count >= 10 or total + amount > 50000:
            raise APIError(409, "RISK_WITHDRAWAL_LIMIT")
    paid, refunded = (
        await session.execute(
            select(
                func.count(), func.count().filter(Order.payment_status == PaymentStatus.REFUNDED)
            ).where(Order.promoter_id == agent, Order.paid_at > now - timedelta(days=7))
        )
    ).one()
    if paid >= 10 and refunded * 2 >= paid:
        raise APIError(409, "RISK_REFUND_RATE")
