import uuid

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import func, select

from ..db import get_session
from ..errors import APIError
from ..models import (
    PaymentInbox,
    ReconciliationCase,
    ReconciliationClaim,
    User,
    UserRole,
    WorkerHealth,
)
from ..operations import health_state
from ..presentation import iso_utc
from ..security import Identity, current_admin_id, current_admin_identity, verify_write_identity

router = APIRouter(prefix="/api/admin", tags=["operations"])


class WorkerState(BaseModel):
    name: str
    state: str
    lastSuccessAt: str | None
    lastError: str | None


class SystemHealth(BaseModel):
    workers: list[WorkerState]
    unresolvedCases: int
    exhaustedPaymentEvents: int


class AuditCase(BaseModel):
    id: str
    detail: str
    status: str
    firstSeenAt: str
    lastSeenAt: str
    acknowledgedBy: str | None
    ownerName: str | None
    canTakeOver: bool


class CasePage(BaseModel):
    items: list[AuditCase]
    total: int
    page: int
    pageSize: int


def inactive_owner(owner):
    return owner is None or not owner.is_active or owner.role != UserRole.ADMIN


def case_json(item, owner):
    return {
        "id": item.id,
        "detail": item.detail,
        "status": item.status,
        "firstSeenAt": iso_utc(item.first_seen_at),
        "lastSeenAt": iso_utc(item.last_seen_at),
        "acknowledgedBy": str(item.acknowledged_by) if item.acknowledged_by else None,
        "ownerName": owner.display_name if owner else None,
        "canTakeOver": item.status == "acknowledged" and inactive_owner(owner),
    }


@router.get("/system-health", response_model=SystemHealth)
async def system_health(
    _admin: uuid.UUID = Depends(current_admin_id), session=Depends(get_session)
):
    rows = {item.name: item for item in (await session.scalars(select(WorkerHealth))).all()}
    return {
        "workers": [
            {
                "name": name,
                "state": health_state(rows.get(name), age),
                "lastSuccessAt": iso_utc(rows[name].last_success_at)
                if rows.get(name) and rows[name].last_success_at
                else None,
                "lastError": rows[name].last_error if name in rows else None,
            }
            for name, age in (("payment-recovery", 90), ("financial-audit", 900))
        ],
        "unresolvedCases": await session.scalar(
            select(func.count())
            .select_from(ReconciliationCase)
            .where(ReconciliationCase.status != "resolved")
        ),
        "exhaustedPaymentEvents": await session.scalar(
            select(func.count())
            .select_from(PaymentInbox)
            .where(PaymentInbox.status != "processed", PaymentInbox.attempts >= 20)
        ),
    }


@router.get("/reconciliation-cases", response_model=CasePage)
async def audit_cases(
    page: int = Query(1, ge=1, le=10000),
    pageSize: int = Query(20, ge=1, le=100),
    _admin: uuid.UUID = Depends(current_admin_id),
    session=Depends(get_session),
):
    condition = ReconciliationCase.status != "resolved"
    rows = (
        await session.execute(
            select(ReconciliationCase, User)
            .outerjoin(User, User.id == ReconciliationCase.acknowledged_by)
            .where(condition)
            .order_by(ReconciliationCase.last_seen_at.desc(), ReconciliationCase.id)
            .offset((page - 1) * pageSize)
            .limit(pageSize)
        )
    ).all()
    return {
        "items": [case_json(item, owner) for item, owner in rows],
        "page": page,
        "pageSize": pageSize,
        "total": await session.scalar(
            select(func.count()).select_from(ReconciliationCase).where(condition)
        ),
    }


@router.post("/reconciliation-cases/{case_id}/acknowledge", response_model=AuditCase)
async def acknowledge(
    case_id: str, request: Request, admin: Identity = Depends(current_admin_identity)
):
    async with request.app.state.session_factory() as session:
        async with session.begin():
            prior = await session.scalar(
                select(ReconciliationCase.acknowledged_by).where(ReconciliationCase.id == case_id)
            )
            await verify_write_identity(session, admin, (prior,) if prior else ())
            item = await session.scalar(
                select(ReconciliationCase).where(ReconciliationCase.id == case_id).with_for_update()
            )
            if item is None:
                raise APIError(404, "RECONCILIATION_CASE_NOT_FOUND")
            if item.status == "resolved":
                raise APIError(409, "RECONCILIATION_CASE_RESOLVED")
            actor = await session.get(User, admin.user_id)
            if item.acknowledged_by == admin.user_id:
                return case_json(item, actor)
            if item.acknowledged_by != prior or (
                prior and not inactive_owner(await session.get(User, prior))
            ):
                raise APIError(409, "RECONCILIATION_CASE_ALREADY_CLAIMED")
            session.add(
                ReconciliationClaim(
                    case_id=item.id, previous_owner_id=prior, actor_id=admin.user_id
                )
            )
            item.status, item.acknowledged_by = "acknowledged", admin.user_id
            return case_json(item, actor)
