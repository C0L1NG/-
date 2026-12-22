import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    text,
)
from sqlalchemy.dialects.postgresql import ENUM, TIMESTAMP, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class UserRole(str, Enum):
    ADMIN = "admin"
    AGENT = "agent"


class PaymentStatus(str, Enum):
    PENDING = "pending"
    PAID = "paid"
    FAILED = "failed"
    REFUNDED = "refunded"


class SettlementStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    SETTLED = "settled"
    REVERSED = "reversed"


class CommissionRole(str, Enum):
    PROMOTER = "promoter"
    PARENT = "parent"


def pg_enum(kind: type[Enum], name: str) -> ENUM:
    return ENUM(
        kind,
        name=name,
        values_callable=lambda values: [item.value for item in values],
        create_type=False,
    )


def uuid_id() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def created_at() -> Mapped[datetime]:
    return mapped_column(
        TIMESTAMP(timezone=True, precision=6),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
