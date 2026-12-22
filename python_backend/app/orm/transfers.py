import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column

from .base import (
    Base,
    created_at,
)


class TransferJob(Base):
    __tablename__ = "transfer_jobs"
    replacement_epoch: Mapped[uuid.UUID | None]
    replacement_fingerprint: Mapped[str | None] = mapped_column(Text)
    replacement_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    __table_args__ = (
        Index(
            "transfer_due",
            "next_check",
            postgresql_where=text("state <> 'success' AND state <> 'failed'"),
        ),
        CheckConstraint(
            "state IN ('queued','unknown','waiting','success','failed','blocked')",
            name="transfer_state",
        ),
    )
    withdrawal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("withdrawals.id"), primary_key=True)
    block_reason: Mapped[str | None] = mapped_column(String(48))
    replacement: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    replacement_version: Mapped[int | None]
    merchant: Mapped[str] = mapped_column(String(32))
    app_id: Mapped[str] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(32), server_default=text("'queued'"))
    bill_no: Mapped[str | None] = mapped_column(String(64), unique=True)
    package: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    next_check: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = created_at()


class CheckoutIntent(Base):
    __tablename__ = "checkout_intents"
    query_version: Mapped[int] = mapped_column(server_default=text("0"))
    __table_args__ = (Index("checkout_due", "next_check"),)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    payer_hash: Mapped[str] = mapped_column(String(64))
    next_check: Mapped[datetime] = created_at()
    channel_state: Mapped[str] = mapped_column(String(32), server_default=text("'PENDING'"))
    prepay_id: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = created_at()


class TenantBinding(Base):
    __tablename__ = "tenant_binding"
    __table_args__ = (
        CheckConstraint("singleton", name="tenant_singleton"),
        CheckConstraint("tenant_id ~ '^[a-z][a-z0-9-]{1,47}$'", name="tenant_name_valid"),
    )
    singleton: Mapped[bool] = mapped_column(Boolean, primary_key=True, server_default=text("true"))
    tenant_id: Mapped[str] = mapped_column(String(48))
    bound_at: Mapped[datetime] = created_at()


class PayoutGate(Base):
    __tablename__ = "payout_gate"
    first_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    __table_args__ = (
        CheckConstraint("singleton", name="payout_gate_singleton_check"),
        CheckConstraint(
            "first_admin IS DISTINCT FROM second_admin OR first_admin IS NULL",
            name="payout_gate_check",
        ),
    )
    singleton: Mapped[bool] = mapped_column(primary_key=True, server_default=text("true"))
    epoch: Mapped[uuid.UUID] = mapped_column(server_default=text("gen_random_uuid()"))
    fingerprint: Mapped[str | None] = mapped_column(Text)
    revision: Mapped[str | None] = mapped_column(Text)
    snapshot: Mapped[str | None] = mapped_column(Text)
    prepared_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    heartbeat: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    first_admin: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    second_admin: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    first_version: Mapped[int | None]
    second_version: Mapped[int | None]


class PayoutInstruction(Base):
    __tablename__ = "payout_instructions"
    __table_args__ = (
        CheckConstraint("(merchant IS NULL)=(app_id IS NULL)", name="payout_instructions_check"),
    )
    withdrawal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("withdrawals.id"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    reviewer: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    claimant: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    reviewer_version: Mapped[int | None]
    claimant_version: Mapped[int | None]
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payout_accounts.id"))
    merchant: Mapped[str | None] = mapped_column(String(32))
    app_id: Mapped[str | None] = mapped_column(String(32))
    epoch: Mapped[uuid.UUID | None]
    fingerprint: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()


class ChannelTime(Base):
    __tablename__ = "channel_times"
    reference: Mapped[str] = mapped_column(Text, primary_key=True)
    refund: Mapped[bool] = mapped_column(primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"))
    occurred_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True))


class BillReport(Base):
    __tablename__ = "bill_reports"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date)
    merchant: Mapped[str] = mapped_column(Text)
    app_id: Mapped[str] = mapped_column(Text)
    channel_count: Mapped[int]
    local_count: Mapped[int]
    differences: Mapped[list] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_at()


class BillReview(Base):
    __tablename__ = "bill_reviews"
    case_id: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        Index("bill_case_stage", "case_id", "stage", unique=True),
        CheckConstraint("stage IN ('claim','verify')", name="bill_reviews_stage_check"),
    )
    report: Mapped[uuid.UUID] = mapped_column(ForeignKey("bill_reports.id"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    stage: Mapped[str] = mapped_column(Text, primary_key=True)
    actor: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()
