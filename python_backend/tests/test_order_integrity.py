from dataclasses import replace

import pytest
from sqlalchemy import select, update
from test_financial_lifecycle import notice, seed

from app.domains.orders.service import CreateOrder, create_order_record
from app.errors import APIError
from app.models import Order, User, UserRole
from app.payments import accept_payment_notice
from app.reconciliation import reconcile
from app.security import Identity


@pytest.mark.asyncio
async def test_order_retry_remains_idempotent_after_promoter_disabled(postgres):
    agent, _, order = await seed(postgres)
    async with postgres() as session, session.begin():
        admin = User(role=UserRole.ADMIN)
        session.add(admin)
        await session.flush()
        actor = Identity(admin.id, admin.role, admin.token_version)
        await session.execute(update(User).where(User.id == agent.id).values(is_active=False))

    command = CreateOrder(
        order.order_no, order.customer_id, agent.id, order.total_amount, order.profit_amount
    )
    assert await create_order_record(command, actor, postgres) == {
        "orderId": str(order.id),
        "status": "pending",
    }
    with pytest.raises(APIError, match="ORDER_NUMBER_CONFLICT"):
        await create_order_record(replace(command, customer_id="different"), actor, postgres)
    with pytest.raises(APIError, match="AGENT_NOT_FOUND"):
        await create_order_record(replace(command, order_no="brand-new"), actor, postgres)
    async with postgres() as session:
        assert (await session.scalars(select(Order.id))).all() == [order.id]


@pytest.mark.asyncio
@pytest.mark.parametrize("damage", ["marked_settled", "settlement_erased", "marked_reversed"])
async def test_reconcile_state_against_original_postings(postgres, damage):
    _, _, order = await seed(postgres)
    if damage == "marked_settled":
        values = {"payment_status": "paid", "settlement_status": "settled"}
    else:
        await accept_payment_notice(notice(order), postgres)
        assert await reconcile(postgres) == []
        values = (
            {"settlement_status": "pending", "settled_at": None}
            if damage == "settlement_erased"
            else {"settlement_status": "reversed"}
        )

    async with postgres() as session, session.begin():
        await session.execute(update(Order).where(Order.id == order.id).values(**values))
    discrepancies = await reconcile(postgres)
    assert any(str(order.id) in issue and "settlement state" in issue for issue in discrepancies)
