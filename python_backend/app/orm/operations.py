import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import (
    Base,
    created_at,
    uuid_id,
)


class AuthRateLimit(Base):
    __tablename__ = "auth_rate_limits"
    __table_args__ = (
        Index("auth_rate_limits_window_idx", "window_start"),
        CheckConstraint("attempts > 0", name="auth_rate_limits_attempts_check"),
    )
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_start: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False)


class WorkerHealth(Base):
    __tablename__ = "worker_health"
    name: Mapped[str] = mapped_column(String(80), primary_key=True)
    last_success_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(80))
    updated_at: Mapped[datetime] = created_at()


class DestinationHold(Base):
    __tablename__ = "withdrawal_destination_holds"
    withdrawal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("withdrawals.id", ondelete="RESTRICT"), primary_key=True
    )
    reason: Mapped[str] = mapped_column(String(64))


class PayoutControl(Base):
    __tablename__ = "payout_controls"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )
    paused: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = created_at()


class ReconciliationCase(Base):
    inbox_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("payment_inbox.id", ondelete="RESTRICT"), unique=True
    )
    __tablename__ = "reconciliation_cases"
    __table_args__ = (
        Index("reconciliation_cases_status_idx", "status", "last_seen_at", "id"),
        CheckConstraint(
            "status IN ('open','acknowledged','resolved')", name="reconciliation_cases_status_check"
        ),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'open'"))
    first_seen_at: Mapped[datetime] = created_at()
    last_seen_at: Mapped[datetime] = created_at()
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))


class ReconciliationClaim(Base):
    __tablename__ = "reconciliation_claims"
    __table_args__ = (Index("reconciliation_claims_case_idx", "case_id", "created_at"),)
    id: Mapped[uuid.UUID] = uuid_id()
    case_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("reconciliation_cases.id", ondelete="RESTRICT")
    )
    previous_owner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    created_at: Mapped[datetime] = created_at()


class LegacyWithdrawal(Base):
    __tablename__ = "legacy_withdrawals"
    withdrawal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("withdrawals.id", ondelete="RESTRICT"), primary_key=True
    )
    original_status: Mapped[str] = mapped_column(String(20))


class WithdrawalEvidence(Base):
    __tablename__ = "withdrawal_evidence"
    __table_args__ = (UniqueConstraint("withdrawal_id", "channel_reference"),)
    id: Mapped[uuid.UUID] = uuid_id()
    withdrawal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("withdrawals.id", ondelete="RESTRICT")
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    channel_reference: Mapped[str] = mapped_column(String(128))
    reason: Mapped[str] = mapped_column(String(256))
    snapshot: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_at()


class RefundResolution(Base):
    __tablename__ = "refund_resolutions"
    inbox_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payment_inbox.id", ondelete="RESTRICT"), primary_key=True
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    owning_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id", ondelete="RESTRICT"))
    channel_reference: Mapped[str] = mapped_column(String(128))
    reason: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[datetime] = created_at()


class OperatorAudit(Base):
    __tablename__ = "operator_audit"
    reason: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        Index(
            "operator_dispatch_target",
            "target",
            postgresql_where=text("operation='transfer.dispatch'"),
        ),
        Index("operator_time_idx", text("created_at DESC"), "id"),
    )
    id: Mapped[uuid.UUID] = uuid_id()
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    operation: Mapped[str] = mapped_column(String(128))
    target: Mapped[uuid.UUID | None]
    status: Mapped[int]
    code: Mapped[str | None] = mapped_column(String(80))
    request_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = created_at()


class AdminCounter(Base):
    __tablename__ = "admin_counters"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    last_step: Mapped[int] = mapped_column(BigInteger)


class PayoutReview(Base):
    __tablename__ = "payout_reviews"
    withdrawal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("withdrawals.id"), primary_key=True)
    reviewer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    version: Mapped[int]
    created_at: Mapped[datetime] = created_at()
