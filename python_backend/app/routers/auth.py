"""Admin password login and a short-lived, single-use mini-program to Web bridge."""

import asyncio
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update

from ..controls import authenticate_admin, stamp
from ..db import get_session
from ..errors import APIError
from ..models import User, UserRole, WebLoginTicket
from ..schemas import LoginTicket, SessionLogin
from ..security import (
    Identity,
    current_admin_identity,
    current_agent_identity,
    require_identity,
    sign_token,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["authentication"])


class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=512)


def login_response(user: User, request: Request) -> JSONResponse:
    token = sign_token(user.id, request, user.role, user.token_version or 0)
    response = JSONResponse(
        {"accessToken": token, "expiresIn": 7200, "role": user.role.value},
        headers={"Cache-Control": "no-store"},
    )
    response.set_cookie(
        "admin_access_token" if user.role == UserRole.ADMIN else "agent_access_token",
        token,
        max_age=7200,
        path="/",
        httponly=True,
        secure=request.app.state.settings.secure_cookies,
        samesite="lax",
    )
    response.delete_cookie(
        "agent_access_token" if user.role == UserRole.ADMIN else "admin_access_token", path="/"
    )
    return response


@router.post("/admin/login", response_model=SessionLogin)
async def admin_login(body: LoginBody, request: Request, session=Depends(get_session)):
    user = await session.scalar(
        select(User).where(User.login_name == body.username, User.role == UserRole.ADMIN)
    )
    # Hash on the worker thread; use a dummy hash for absent usernames to avoid cheap probes.
    encoded = user.password_hash if user else request.app.state.dummy_password_hash
    user_id = user.id if user else None
    version = user.token_version if user else None
    await session.rollback()
    valid = await asyncio.to_thread(verify_password, body.password, encoded)
    if not valid or user_id is None:
        raise APIError(401, "INVALID_CREDENTIALS", "Username or password is incorrect")
    user = await session.scalar(
        select(User).where(
            User.id == user_id,
            User.login_name == body.username,
            User.role == UserRole.ADMIN,
            User.is_active.is_(True),
            User.token_version == version,
            User.password_hash == encoded,
        )
    )
    if not user:
        raise APIError(401, "INVALID_CREDENTIALS", "Username or password is incorrect")
    await authenticate_admin(request, session, user)
    response = login_response(user, request)
    if request.app.state.mfa:
        await session.commit()
    return response


@router.post("/web-ticket", response_model=LoginTicket)
async def web_ticket(request: Request, identity: Identity = Depends(current_agent_identity)):
    return await create_ticket(request, identity)


@router.post("/admin/web-ticket", response_model=LoginTicket)
async def admin_web_ticket(request: Request, identity: Identity = Depends(current_admin_identity)):
    return await create_ticket(request, identity)


async def create_ticket(request: Request, identity: Identity):
    ticket = secrets.token_urlsafe(32)
    if identity.role == UserRole.ADMIN and request.app.state.mfa:
        ticket += (
            "."
            + hmac.digest(
                stamp(request, identity.user_id).encode(), ticket.encode(), "sha256"
            ).hex()
        )
    async with request.app.state.session_factory() as session:
        async with session.begin():
            user = await session.scalar(
                select(User).where(User.id == identity.user_id).with_for_update()
            )
            if (
                not user
                or not user.is_active
                or user.role != identity.role
                or user.token_version != identity.token_version
            ):
                raise APIError(401, "SESSION_REVOKED")
            session.add(
                WebLoginTicket(
                    id=hashlib.sha256(ticket.encode()).hexdigest(),
                    user_id=identity.user_id,
                    role=user.role.value,
                    token_version=identity.token_version,
                    expires_at=datetime.now(timezone.utc) + timedelta(seconds=60),
                )
            )
    return {"ticket": ticket, "expiresIn": 60}


class ExchangeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket: str = Field(min_length=32, max_length=128)


class AdminWechatBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=128)


@router.post("/wechat/admin-login", response_model=SessionLogin)
async def admin_wechat_login(body: AdminWechatBody, request: Request, session=Depends(get_session)):
    if request.app.state.admin_wechat is None:
        raise APIError(501, "WECHAT_NOT_CONFIGURED")
    external = await request.app.state.admin_wechat.code2session(body.code)
    user = await session.scalar(
        select(User).where(
            User.wechat_open_id == external.open_id,
            User.role == UserRole.ADMIN,
            User.is_active.is_(True),
        )
    )
    if not user:
        raise APIError(403, "ADMIN_WECHAT_IDENTITY_NOT_LINKED")
    await authenticate_admin(request, session, user)
    response = login_response(user, request)
    if request.app.state.mfa:
        await session.commit()
    return response


@router.post("/web/exchange", response_model=SessionLogin)
async def exchange_ticket(body: ExchangeBody, request: Request):
    async with request.app.state.session_factory() as session:
        async with session.begin():
            ticket = await session.scalar(
                select(WebLoginTicket)
                .where(WebLoginTicket.id == hashlib.sha256(body.ticket.encode()).hexdigest())
                .with_for_update()
            )
            if not ticket or ticket.consumed_at or ticket.expires_at <= datetime.now(timezone.utc):
                raise APIError(401, "LOGIN_TICKET_EXPIRED")
            user = await session.get(User, ticket.user_id)
            if (
                not user
                or not user.is_active
                or user.role.value != ticket.role
                or user.token_version != ticket.token_version
            ):
                raise APIError(401, "SESSION_REVOKED")
            if user.role == UserRole.ADMIN:
                if request.app.state.mfa:
                    raw, _, proof = body.ticket.partition(".")
                    expected = hmac.digest(
                        stamp(request, user.id).encode(), raw.encode(), "sha256"
                    ).hex()
                    if proof != expected:
                        raise APIError(401, "LOGIN_TICKET_EXPIRED")
                request.state.actor = user.id
            ticket.consumed_at = datetime.now(timezone.utc)
            return login_response(user, request)


async def revoke_session(request: Request, role: UserRole) -> None:
    name = "admin_access_token" if role == UserRole.ADMIN else "agent_access_token"
    auth = request.headers.get("authorization", "")
    if not request.cookies.get(name) and not auth:
        return
    from fastapi.security import HTTPAuthorizationCredentials

    credentials = (
        HTTPAuthorizationCredentials(scheme="Bearer", credentials=auth[7:])
        if auth[:7].lower() == "bearer "
        else None
    )
    async with request.app.state.session_factory() as session:
        audience = (
            request.app.state.settings.admin_jwt_audience
            if role == UserRole.ADMIN
            else request.app.state.settings.jwt_audience
        )
        try:
            identity = await require_identity(request, session, role, audience, credentials)
        except APIError as exc:
            if exc.status_code == 401:
                return
            raise
        await session.execute(
            update(User)
            .where(
                User.id == identity.user_id,
                User.role == identity.role,
                User.token_version == identity.token_version,
            )
            .values(token_version=User.token_version + 1)
        )
        await session.commit()


@router.post("/admin/logout")
async def admin_logout(request: Request):
    await revoke_session(request, UserRole.ADMIN)
    response = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
    response.delete_cookie("admin_access_token", path="/")
    return response
