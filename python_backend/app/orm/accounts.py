import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import (
    Base,
    CommissionRole,
    PaymentStatus,
    SettlementStatus,
    UserRole,
    created_at,
    pg_enum,
    uuid_id,
)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role <> 'agent' OR referral_code IS NOT NULL", name="users_agent_referral_code_check"
        ),
        Index("users_referral_code_key", "referral_code", unique=True),
        Index("users_parent_id_idx", "parent_id"),
        Index("users_wechat_open_id_key", "wechat_open_id", unique=True),
        Index("users_wechat_union_id_key", "wechat_union_id", unique=True),
        CheckConstraint("token_version >= 0", name="users_token_version_check"),
    )

    id: Mapped[uuid.UUID] = uuid_id()
    role: Mapped[UserRole] = mapped_column(
        pg_enum(UserRole, "user_role"), nullable=False, server_default=text("'agent'")
    )
    display_name: Mapped[str | None] = mapped_column(String(80))
    avatar_url: Mapped[str | None] = mapped_column(String(512))
    wechat_open_id: Mapped[str | None] = mapped_column(String(64))
    wechat_union_id: Mapped[str | None] = mapped_column(String(64))
    referral_code: Mapped[str | None] = mapped_column(String(64))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "users.id", name="users_parent_id_fkey", ondelete="RESTRICT", onupdate="CASCADE"
        ),
    )
    parent_bound_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True, precision=6))
    login_name: Mapped[str | None] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(256))
    # Read only during approval checks. Legacy upgrades also use this mapper.
    __mapper_args__ = {"exclude_properties": ["approval_version"]}
    approval_version = mapped_column(Integer, server_default=text("0"))
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True, precision=6),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
        onupdate=text("CURRENT_TIMESTAMP"),
    )


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("total_amount >= 0", name="orders_total_amount_nonnegative"),
        CheckConstraint("profit_amount >= 0", name="orders_profit_amount_nonnegative"),
        CheckConstraint("profit_amount <= total_amount", name="orders_profit_within_total"),
        Index("orders_order_no_key", "order_no", unique=True),
        Index("orders_customer_id_idx", "customer_id"),
        Index("customer_order_rate", "customer_id", "created_at"),
        Index("agent_order_rate", "promoter_id", "created_at"),
        Index("orders_promoter_id_idx", "promoter_id"),
        Index("orders_paid_at_idx", "paid_at", "id"),
        Index("orders_settled_at_idx", "settled_at", "id"),
        Index(
            "orders_refund_pending_idx",
            "promoter_id",
            "attribution_parent_id",
            postgresql_where=text("refund_pending"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_id()
    order_no: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_id: Mapped[str] = mapped_column(String(128), nullable=False)
    promoter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "users.id", name="orders_promoter_id_fkey", ondelete="RESTRICT", onupdate="CASCADE"
        ),
        nullable=False,
    )
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    profit_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    payment_status: Mapped[PaymentStatus] = mapped_column(
        pg_enum(PaymentStatus, "payment_status"), nullable=False, server_default=text("'pending'")
    )
    settlement_status: Mapped[SettlementStatus] = mapped_column(
        pg_enum(SettlementStatus, "settlement_status"),
        nullable=False,
        server_default=text("'pending'"),
    )
    attribution_parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    attribution_locked_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True, precision=6)
    )
    rule_version: Mapped[str] = mapped_column(
        String(40), nullable=False, server_default=text("'two_level_v1'")
    )
    paid_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True, precision=6))
    settled_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True, precision=6))
    refunded_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True, precision=6))
    payment_reference: Mapped[str | None] = mapped_column(String(128), unique=True)
    refund_pending: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True, precision=6),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
        onupdate=text("CURRENT_TIMESTAMP"),
    )


class Wallet(Base):
    __tablename__ = "wallets"
    __table_args__ = (
        CheckConstraint("balance >= 0", name="wallets_balance_nonnegative"),
        CheckConstraint("frozen_balance >= 0", name="wallets_frozen_balance_nonnegative"),
        CheckConstraint("total_earned >= 0", name="wallets_total_earned_nonnegative"),
        Index("wallets_user_id_key", "user_id", unique=True),
        CheckConstraint("debt_balance >= 0", name="wallets_debt_nonnegative"),
    )

    id: Mapped[uuid.UUID] = uuid_id()
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "users.id", name="wallets_user_id_fkey", ondelete="RESTRICT", onupdate="CASCADE"
        ),
        nullable=False,
    )
    balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0")
    )
    frozen_balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0")
    )
    total_earned: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0")
    )
    debt_balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0")
    )
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True, precision=6),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
        onupdate=text("CURRENT_TIMESTAMP"),
    )


class CommissionLog(Base):
    __tablename__ = "commission_logs"
    __table_args__ = (
        CheckConstraint("rate >= 0 AND rate <= 1", name="commission_logs_rate_range"),
        CheckConstraint("commission_amount >= 0", name="commission_logs_amount_nonnegative"),
        Index("commission_logs_order_id_role_type_key", "order_id", "role_type", unique=True),
        Index("commission_logs_recipient_id_created_at_idx", "recipient_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = uuid_id()
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "orders.id",
            name="commission_logs_order_id_fkey",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    recipient_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "users.id",
            name="commission_logs_recipient_id_fkey",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    role_type: Mapped[CommissionRole] = mapped_column(
        pg_enum(CommissionRole, "commission_role"), nullable=False
    )
    rate: Mapped[Decimal] = mapped_column(Numeric(7, 6), nullable=False)
    commission_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    created_at: Mapped[datetime] = created_at()


class PlatformCommissionLog(Base):
    __tablename__ = "platform_commission_logs"
    __table_args__ = (
        CheckConstraint("rate >= 0 AND rate <= 1", name="platform_commission_logs_rate_range"),
        CheckConstraint(
            "commission_amount >= 0", name="platform_commission_logs_amount_nonnegative"
        ),
        Index("platform_commission_logs_order_id_key", "order_id", unique=True),
        Index("platform_commission_logs_created_at_idx", "created_at", "id"),
    )

    id: Mapped[uuid.UUID] = uuid_id()
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "orders.id",
            name="platform_commission_logs_order_id_fkey",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    rate: Mapped[Decimal] = mapped_column(Numeric(7, 6), nullable=False)
    commission_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    created_at: Mapped[datetime] = created_at()


class PlatformWallet(Base):
    __tablename__ = "platform_wallets"
    __table_args__ = (
        CheckConstraint("balance >= 0", name="platform_wallets_balance_check"),
        CheckConstraint("frozen_balance >= 0", name="platform_wallets_frozen_balance_check"),
        CheckConstraint("total_earned >= 0", name="platform_wallets_total_earned_check"),
        CheckConstraint("debt_balance >= 0", name="platform_wallets_debt_balance_check"),
        CheckConstraint("id = 'platform'", name="platform_wallets_id_check"),
    )
    id: Mapped[str] = mapped_column(String(20), primary_key=True, server_default=text("'platform'"))
    balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0")
    )
    frozen_balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0")
    )
    total_earned: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0")
    )
    debt_balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0")
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True, precision=6),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )


class WalletMovement(Base):
    __tablename__ = "wallet_movements"
    __table_args__ = (
        Index(
            "wallet_movements_business_kind_account_key",
            "business_id",
            "kind",
            "account_key",
            unique=True,
        ),
        Index("wallet_movements_account_time_idx", "account_key", "created_at", "id"),
        Index("wallet_movements_user_kind_time_idx", "user_id", "kind", "created_at", "id"),
        CheckConstraint("amount >= 0", name="wallet_movements_amount_check"),
        CheckConstraint(
            """(kind <> 'refund' OR (debt_delta >= 0 AND debt_delta <= amount AND balance_delta <= 0))
AND (kind NOT IN ('commission','withdrawal_release') OR
     (debt_delta >= -amount AND debt_delta <= 0 AND balance_delta >= 0))""",
            name="wallet_movements_direction_check",
        ),
        CheckConstraint(
            "kind IN ('opening','commission','refund','withdrawal_hold','withdrawal_paid','withdrawal_release')",
            name="wallet_movements_kind_check",
        ),
        CheckConstraint(
            "(user_id IS NULL AND account_key = 'platform') OR (user_id IS NOT NULL AND account_key = user_id::text)",
            name="wallet_movements_check",
        ),
    )
    id: Mapped[uuid.UUID] = uuid_id()
    account_key: Mapped[str] = mapped_column(String(40), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    business_id: Mapped[str] = mapped_column(String(128), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    balance_delta: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    frozen_delta: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0")
    )
    earned_delta: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0")
    )
    debt_delta: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0")
    )
    created_at: Mapped[datetime] = created_at()


class PayoutDestinationAccess(Base):
    __tablename__ = "payout_destination_access"
    id: Mapped[uuid.UUID] = uuid_id()
    withdrawal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("withdrawals.id", ondelete="RESTRICT")
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    version: Mapped[int]
    created_at: Mapped[datetime] = created_at()
