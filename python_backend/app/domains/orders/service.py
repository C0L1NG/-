"""Order creation use case. Owns identity, idempotency and attribution transaction."""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select, text

from ...controls import risk_check
from ...errors import APIError
from ...models import Order, User, UserRole
from ...security import Identity, verify_write_identity


@dataclass(frozen=True)
class CreateOrder:
    order_no: str
    customer_id: str
    promoter_id: uuid.UUID
    total_amount: Decimal
    profit_amount: Decimal


async def create_order_record(command: CreateOrder, identity: Identity, session_factory):
    if command.profit_amount > command.total_amount:
        raise APIError(400, "PROFIT_EXCEEDS_TOTAL")
    async with session_factory() as session:
        async with session.begin():
            await verify_write_identity(session, identity, (command.promoter_id,))
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": f"order-number:{command.order_no}"},
            )
            prior = await session.scalar(select(Order).where(Order.order_no == command.order_no))
            if prior:
                if (
                    prior.customer_id,
                    prior.promoter_id,
                    prior.total_amount,
                    prior.profit_amount,
                ) != (
                    command.customer_id,
                    command.promoter_id,
                    command.total_amount,
                    command.profit_amount,
                ):
                    raise APIError(409, "ORDER_NUMBER_CONFLICT")
                return {"orderId": str(prior.id), "status": prior.payment_status.value}
            # Lock against concurrent bind; the database trigger creates the snapshot.
            user = await session.scalar(
                select(User)
                .where(
                    User.id == command.promoter_id,
                    User.role == UserRole.AGENT,
                    User.is_active.is_(True),
                )
                .with_for_update(read=True)
            )
            if not user:
                raise APIError(404, "AGENT_NOT_FOUND")
            await risk_check(session, command.promoter_id, customer=command.customer_id)
            order = Order(
                order_no=command.order_no,
                customer_id=command.customer_id,
                promoter_id=command.promoter_id,
                total_amount=command.total_amount,
                profit_amount=command.profit_amount,
            )
            session.add(order)
            await session.flush()
            return {"orderId": str(order.id), "status": order.payment_status.value}
