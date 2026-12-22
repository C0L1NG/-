import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    FetchedValue,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import (
    Base,
    created_at,
    uuid_id,
)


class PaymentEvent(Base):
    __tablename__ = "payment_events"
    id: Mapped[uuid.UUID] = uuid_id()
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = created_at()
    __table_args__ = (
        Index("payment_events_provider_event_key", "provider", "event_id", unique=True),
        CheckConstraint(
            "event_type IN ('paid','refunded')", name="payment_events_event_type_check"
        ),
    )


class Refund(Base):
    __tablename__ = "refunds"
    __table_args__ = (
        Index("refunds_created_at_idx", "created_at", "id"),
        CheckConstraint("total_amount >= 0", name="refunds_total_amount_check"),
        CheckConstraint("platform_amount >= 0", name="refunds_platform_amount_check"),
        CheckConstraint("agent_amount >= 0", name="refunds_agent_amount_check"),
    )
    id: Mapped[uuid.UUID] = uuid_id()
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("orders.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    payment_reference: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    platform_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    agent_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    created_at: Mapped[datetime] = created_at()


class PayoutAccount(Base):
    __tablename__ = "payout_accounts"
    account_scope: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=FetchedValue()
    )
    id: Mapped[uuid.UUID] = uuid_id()
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    account_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    label: Mapped[str] = mapped_column(String(80), nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    verified_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    verification_reference: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = created_at()
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'pending'")
    )
    replaces_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payout_accounts.id", ondelete="RESTRICT")
    )
    rejection_reason: Mapped[str | None] = mapped_column(String(256))
    decided_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True, precision=6))
    __table_args__ = (
        Index(
            "payout_accounts_active_key",
            "user_id",
            "account_scope",
            "provider",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "payout_accounts_pending_key",
            "user_id",
            "account_scope",
            "provider",
            "account_reference",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        CheckConstraint(
            "account_scope IN ('platform','agent') OR (account_scope = 'unassigned' AND status = 'retired')",
            name="payout_accounts_scope_check",
        ),
        CheckConstraint("provider IN ('wechat','bank')", name="payout_accounts_provider_check"),
        CheckConstraint(
            "status IN ('pending','active','retired','rejected')",
            name="payout_accounts_status_check",
        ),
    )


class Withdrawal(Base):
    __tablename__ = "withdrawals"
    id: Mapped[uuid.UUID] = uuid_id()
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payout_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    account_scope: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'pending'")
    )
    idempotency_key: Mapped[str] = mapped_column(String(80), nullable=False)
    payout_reference: Mapped[str | None] = mapped_column(String(128), unique=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    rejection_reason: Mapped[str | None] = mapped_column(String(256))
    failure_reference: Mapped[str | None] = mapped_column(String(128))
    claimed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True, precision=6),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    __table_args__ = (
        Index("withdrawals_user_idempotency_key", "user_id", "idempotency_key", unique=True),
        Index("withdrawals_owner_scope_idx", "user_id", "account_scope", "created_at", "id"),
        Index("withdrawals_status_created_at_idx", "status", "created_at", "id"),
        CheckConstraint(
            "account_scope IN ('agent','platform')", name="withdrawals_account_scope_check"
        ),
        CheckConstraint("amount > 0", name="withdrawals_amount_check"),
        CheckConstraint(
            "status IN ('pending','processing','paid','rejected')", name="withdrawals_status_check"
        ),
        CheckConstraint("version >= 0", name="withdrawals_version_check"),
    )


class WebLoginTicket(Base):
    __tablename__ = "web_login_tickets"
    __table_args__ = (
        Index("web_login_tickets_expiry_idx", "expires_at"),
        CheckConstraint("role IN ('admin','agent')", name="web_login_tickets_role_check"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    token_version: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True, precision=6), nullable=False
    )
    consumed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True, precision=6))


class WithdrawalAction(Base):
    __tablename__ = "withdrawal_actions"
    id: Mapped[uuid.UUID] = uuid_id()
    withdrawal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("withdrawals.id", ondelete="RESTRICT"), nullable=False
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    previous_claimant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    from_status: Mapped[str] = mapped_column(String(20), nullable=False)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    reference: Mapped[str | None] = mapped_column(String(128))
    reason: Mapped[str | None] = mapped_column(String(256))
    created_at: Mapped[datetime] = created_at()
    __table_args__ = (
        Index(
            "withdrawal_actions_withdrawal_id_version_key", "withdrawal_id", "version", unique=True
        ),
        CheckConstraint(
            "action IN ('start','confirm','reject','takeover')",
            name="withdrawal_actions_action_check",
        ),
        CheckConstraint("version > 0", name="withdrawal_actions_version_check"),
    )


class PaymentInbox(Base):
    __tablename__ = "payment_inbox"
    id: Mapped[uuid.UUID] = uuid_id()
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'pending'")
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(String(80))
    next_attempt_at: Mapped[datetime] = created_at()
    created_at: Mapped[datetime] = created_at()
    processed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True, precision=6))
    __table_args__ = (
        Index("payment_inbox_provider_event_id_key", "provider", "event_id", unique=True),
        Index(
            "payment_inbox_retry_idx",
            "next_attempt_at",
            "created_at",
            "id",
            postgresql_where=text("status <> 'processed'"),
        ),
        Index(
            "payment_inbox_order_type_idx",
            text("(payload->>'orderId')"),
            text("(payload->>'type')"),
        ),
        CheckConstraint(
            "status IN ('pending','failed','processed')", name="payment_inbox_status_check"
        ),
        CheckConstraint("attempts >= 0", name="payment_inbox_attempts_check"),
    )
