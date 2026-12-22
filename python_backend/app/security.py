import base64
import hashlib
import hmac
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .controls import stamp
from .db import begin_read_snapshot, get_session
from .errors import APIError
from .models import User, UserRole

UUID_TEXT = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Identity:
    user_id: uuid.UUID
    role: UserRole
    token_version: int


async def require_identity(
    request: Request,
    session: AsyncSession,
    role: UserRole,
    audience: str,
    credentials: HTTPAuthorizationCredentials | None,
) -> Identity:
    bearer = (
        credentials.credentials if credentials and credentials.scheme.lower() == "bearer" else ""
    )
    cookie_name = "admin_access_token" if role == UserRole.ADMIN else "agent_access_token"
    token = bearer or request.cookies.get(cookie_name)
    if not token:
        raise APIError(401, "UNAUTHORIZED", "Valid bearer token required")
    try:
        claims = jwt.decode(
            token,
            request.app.state.settings.jwt_secret,
            algorithms=["HS256"],
            audience=audience,
            issuer=request.app.state.settings.jwt_issuer,
            options={"require": ["sub", "exp", "iss", "aud"]},
        )
    except jwt.PyJWTError as exc:
        raise APIError(401, "UNAUTHORIZED", "Valid bearer token required") from exc
    if claims.get("tid", "") != request.app.state.settings.tenant_id:
        raise APIError(401, "UNAUTHORIZED")
    subject = claims.get("sub")
    if (
        not isinstance(subject, str)
        or not UUID_TEXT.fullmatch(subject)
        or type(claims.get("exp")) is not int
    ):
        raise APIError(401, "UNAUTHORIZED", "Invalid token claims")
    if request.method == "GET":
        # Validate the JWT before acquiring a DB connection; identity and finance share a snapshot.
        await begin_read_snapshot(session)
    user = await session.get(User, uuid.UUID(subject))
    if user is None or user.is_active is False:
        raise APIError(401, "UNAUTHORIZED", "Account not found")
    version = claims.get("ver", 0)
    if type(version) is not int or version < 0 or version != (user.token_version or 0):
        raise APIError(401, "SESSION_REVOKED", "Please sign in again")
    if user.role != role:
        raise APIError(403, "FORBIDDEN", f"{role.name} access only")
    if "purpose" in claims:
        raise APIError(401, "UNAUTHORIZED")
    if role == UserRole.ADMIN and claims.get("mfa", "") != stamp(request, user.id):
        raise APIError(401, "SESSION_REVOKED")
    request.state.actor = user.id
    identity = Identity(user.id, role, version)
    # Mutations own their service transaction. Release the identity read before
    # they borrow a connection; ordinary GETs keep their consistent snapshot.
    if request.method != "GET" or request.url.path == "/api/admin/commission-export":
        await session.rollback()
    return identity


async def require_role(request, session, role, audience, credentials) -> uuid.UUID:
    return (await require_identity(request, session, role, audience, credentials)).user_id


async def current_agent_identity(
    request: Request,
    session: AsyncSession = Depends(get_session),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> Identity:
    return await require_identity(
        request, session, UserRole.AGENT, request.app.state.settings.jwt_audience, credentials
    )


async def current_admin_identity(
    request: Request,
    session: AsyncSession = Depends(get_session),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> Identity:
    return await require_identity(
        request, session, UserRole.ADMIN, request.app.state.settings.admin_jwt_audience, credentials
    )


async def current_agent_id(
    request: Request,
    session: AsyncSession = Depends(get_session),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> uuid.UUID:
    return await require_role(
        request, session, UserRole.AGENT, request.app.state.settings.jwt_audience, credentials
    )


async def current_admin_id(
    request: Request,
    session: AsyncSession = Depends(get_session),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> uuid.UUID:
    return await require_role(
        request, session, UserRole.ADMIN, request.app.state.settings.admin_jwt_audience, credentials
    )


def sign_token(user_id: uuid.UUID, request: Request, role: UserRole, version: int = 0) -> str:
    settings = request.app.state.settings
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user_id),
            **({"tid": settings.tenant_id} if settings.tenant_id else {}),
            "iss": settings.jwt_issuer,
            "aud": settings.admin_jwt_audience if role == UserRole.ADMIN else settings.jwt_audience,
            "ver": version,
            **({"mfa": stamp(request, user_id)} if role == UserRole.ADMIN else {}),
            "iat": now,
            "exp": now + timedelta(hours=2),
        },
        settings.jwt_secret,
        algorithm="HS256",
    )


def sign_agent_token(user_id: uuid.UUID, request: Request, version: int = 0) -> str:
    return sign_token(user_id, request, UserRole.AGENT, version)


def hash_password(password: str) -> str:
    if not 12 <= len(password) <= 512:
        raise ValueError("Password must contain 12 to 512 characters")
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1, maxmem=64 * 1024 * 1024)
    return (
        "scrypt$"
        + base64.urlsafe_b64encode(salt).decode()
        + "$"
        + base64.urlsafe_b64encode(key).decode()
    )


def verify_password(password: str, encoded: str | None) -> bool:
    try:
        kind, salt, expected = (encoded or "").split("$")
        if kind != "scrypt" or len(password) > 512:
            return False
        actual = hashlib.scrypt(
            password.encode(),
            salt=base64.urlsafe_b64decode(salt),
            n=16384,
            r=8,
            p=1,
            maxmem=64 * 1024 * 1024,
        )
        return hmac.compare_digest(actual, base64.urlsafe_b64decode(expected))
    except (ValueError, TypeError):
        return False


async def verify_write_identity(session, identity: Identity, other_users=()):
    """Hold identity validity until commit, with a stable order for multi-user locks."""
    users = (
        await session.scalars(
            select(User)
            .where(User.id.in_({identity.user_id, *other_users}))
            .order_by(User.id)
            # NO KEY UPDATE blocks revocation but permits wallet/log FK key-share checks.
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    ).all()
    user = next((item for item in users if item.id == identity.user_id), None)
    if user is None or not user.is_active or user.token_version != identity.token_version:
        raise APIError(401, "SESSION_REVOKED")
    if user.role != identity.role:
        raise APIError(403, "FORBIDDEN")
