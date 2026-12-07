from datetime import datetime, timezone

import pytest
from sqlalchemy import text, update
from test_financial_lifecycle import seed

from app.models import Order
from app.queries.admin_network import network_page
from app.queries.agent_metrics import today_estimate
from app.schema_inventory import differences, schema_inventory


@pytest.mark.asyncio
@pytest.mark.parametrize("parent", [False, True])
async def test_refund_hold_excluded_from_estimate(postgres, parent):
    seller, mentor, order = await seed(postgres, parent)
    async with postgres() as session, session.begin():
        await session.execute(
            update(Order)
            .where(Order.id == order.id)
            .values(payment_status="paid", paid_at=datetime.now(timezone.utc), refund_pending=True)
        )
    async with postgres() as session:
        assert await today_estimate(session, seller.id) == 0
        if mentor:
            assert await today_estimate(session, mentor.id) == 0
    async with postgres() as session, session.begin():
        await session.execute(
            update(Order).where(Order.id == order.id).values(refund_pending=False)
        )
    async with postgres() as session:
        assert str(await today_estimate(session, seller.id)) == ("49.00" if parent else "70.00")


@pytest.mark.asyncio
async def test_out_of_range_keeps_actual_total_pages(postgres):
    await seed(postgres)
    async with postgres() as session:
        result = await network_page(session, None, 2, 20, None, "")
    assert result["items"] == []
    assert result["total"] == 1 and result["totalPages"] == 1


@pytest.mark.asyncio
async def test_disabled_internal_fk_is_schema_drift(postgres):
    async with postgres() as session, session.begin():
        before = await schema_inventory(session)
        trigger = await session.scalar(
            text("""SELECT t.tgname FROM pg_trigger t
            JOIN pg_constraint k ON k.oid=t.tgconstraint
            WHERE t.tgrelid='wallet_movements'::regclass AND k.contype='f'
            AND t.tgisinternal LIMIT 1""")
        )
        await session.execute(
            text('ALTER TABLE wallet_movements DISABLE TRIGGER "' + trigger + '"')
        )
        assert differences(before, await schema_inventory(session)) == ["foreign_key_triggers"]
        await session.execute(text('ALTER TABLE wallet_movements ENABLE TRIGGER "' + trigger + '"'))
        assert differences(before, await schema_inventory(session)) == []
