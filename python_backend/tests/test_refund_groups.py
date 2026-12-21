import asyncio

import pytest
from sqlalchemy import func, select
from test_finance_scope import api, auth
from test_financial_lifecycle import notice, seed
from test_second_review_regressions import admins

from app.domains.withdrawal.eligibility import has_pending_refund
from app.errors import APIError
from app.models import Order, PaymentEvent, PaymentInbox, ReconciliationCase, Refund
from app.payments import accept_payment_notice, retry_payment_inbox
from app.reconciliation import reconcile

pytestmark = pytest.mark.asyncio


async def early(factory, order, tx):
    refund = notice(order, "refunded").model_copy(update={"transactionId": tx})
    with pytest.raises(APIError, match="ORDER_NOT_PAID"):
        await accept_payment_notice(refund, factory)
    return refund


async def test_exhausted_duplicates(postgres):
    _, _, order = await seed(postgres)
    for _ in range(2):
        await early(postgres, order, "same")
    async with postgres.begin() as s:
        for r in await s.scalars(select(PaymentInbox)):
            r.attempts = 20
    paid = notice(order)
    await asyncio.gather(*[accept_payment_notice(paid, postgres) for _ in range(2)])
    async with postgres() as s:
        assert set(await s.scalars(select(PaymentInbox.status))) == {"processed"}
        assert await s.scalar(select(func.count()).select_from(PaymentEvent)) == 3
        assert await s.scalar(select(func.count()).select_from(Refund)) == 1
    assert (await retry_payment_inbox(postgres))["attempted"] == 0
    assert not await reconcile(postgres)


@pytest.mark.parametrize("keep", [True, False])
async def test_multiple_refunds_require_claim_and_current_evidence(postgres, keep):
    a, b = await admins(postgres)
    _, _, order = await seed(postgres)
    first = await early(postgres, order, "first")
    await early(postgres, order, "second")
    paid = notice(order)
    for _ in range(2):
        with pytest.raises(APIError, match="MULTIPLE_REFUND_CONFLICT"):
            await accept_payment_notice(paid, postgres)
    with pytest.raises(APIError, match="MULTIPLE_REFUND_CONFLICT"):
        await accept_payment_notice(notice(order), postgres)
    async with postgres() as s:
        case = (await s.scalars(select(ReconciliationCase))).one()
        assert await has_pending_refund(s, None, "platform")
        assert await has_pending_refund(s, order.promoter_id, "agent")
    assert await reconcile(postgres) == [case.detail]
    async with api(postgres) as c:
        path = f"/api/admin/payment-events/{case.inbox_id}"

        async def snapshot():
            return (await c.get(path + "/resolution", headers=auth(a))).json()

        result = await snapshot()
        assert result["canClaim"] and len(result["refunds"]) == 2
        assert (
            await c.post(f"/api/admin/reconciliation-cases/{case.id}/acknowledge", headers=auth(a))
        ).status_code == 200
        body = {
            "channelReference": "verified-009",
            "reason": "channel checked",
            "expectedVersion": result["version"],
            "validRefund": result["refunds"][1]["id"] if keep else "none",
        }

        async def submit(user):
            return await c.post(path + "/resolve", headers=auth(user), json=body)

        assert (await submit(b)).status_code == 409
        await early(postgres, order, "third")
        assert (await submit(a)).status_code == 409
        body["expectedVersion"] = (await snapshot())["version"]
        responses = await asyncio.gather(submit(a), submit(a))
        assert sorted(r.status_code for r in responses) == [200, 409]
        assert (await snapshot())["actorId"] == str(a.id)
    assert (await accept_payment_notice(first, postgres))["status"] == "already_processed"
    repeat = first.model_copy(update={"eventId": "new-delivery-id"})
    assert (await accept_payment_notice(repeat, postgres))["status"] == "already_processed"
    async with postgres() as s:
        current = await s.get(Order, order.id)
        assert not current.refund_pending
        assert current.payment_status.value == ("refunded" if keep else "paid")
        assert await s.scalar(select(func.count()).select_from(Refund)) == int(keep)
        assert set(await s.scalars(select(PaymentInbox.status))) == {"processed"}
    assert not await reconcile(postgres)


async def test_inventory_catches_unowned_hold_and_historical_duplicate(postgres):
    from tools.refund_recovery import inventory

    _, _, order = await seed(postgres)
    duplicate = await early(postgres, order, "duplicate")
    async with postgres() as s:
        assert (await inventory(s))["holds"] == [order.id]
    assert any("without active" in issue for issue in await reconcile(postgres))
    await accept_payment_notice(notice(order), postgres)
    async with postgres.begin() as s:
        payload = duplicate.model_copy(update={"eventId": "legacy"}).model_dump(mode="json")
        row = PaymentInbox(
            provider=duplicate.provider,
            event_id="legacy",
            payload_hash="x" * 64,
            payload=payload,
            status="failed",
            last_error="ORDER_NOT_PAID",
            attempts=20,
        )
        s.add(row)
    async with postgres() as s:
        assert (await inventory(s))["duplicates"] == [row.id]
    from app.payments import process_payment_inbox

    await process_payment_inbox(row.id, postgres)
    assert not await reconcile(postgres)


async def test_cursor_and_rank_snapshot(postgres):
    from app.queries.admin_network import network_page
    from app.queries.agent_activity import activity_page

    seller, _, order = await seed(postgres)
    await accept_payment_notice(notice(order), postgres)
    await accept_payment_notice(notice(order, "refunded"), postgres)
    async with postgres() as s:
        first = await activity_page(s, seller.id, 1, 1, None, None, cursor="start")
        rank = await network_page(s, None, 1, 1, None, "", snapshot=True, detailed=True)
    _, _, new = await seed(postgres)
    async with postgres.begin() as s:
        new = Order(
            order_no="recent",
            customer_id="client",
            promoter_id=seller.id,
            total_amount=order.total_amount,
            profit_amount=order.profit_amount,
        )
        s.add(new)
    await accept_payment_notice(notice(new), postgres)
    async with postgres() as s:
        second = await activity_page(s, seller.id, 2, 1, None, None, cursor=first["nextCursor"])
        assert second["nextCursor"] is None and second["total"] == 2
        assert first["items"][0]["id"] != second["items"][0]["id"]
        assert second["items"][0]["orderNo"] == order.order_no
        assert (await network_page(s, None, 1, 1, None, "", snapshot=True, detailed=True))[
            "rankVersion"
        ] != rank["rankVersion"]
        with pytest.raises(APIError, match="INVALID_ACTIVITY_CURSOR"):
            await activity_page(s, seller.id, 2, 1, None, None, cursor="broken")


async def test_opt_in_pages_keep_rbac_and_legacy_shapes(postgres):
    agent, parent, order = await seed(postgres, has_parent=True)
    admin, _ = await admins(postgres)
    await accept_payment_notice(notice(order), postgres)
    await accept_payment_notice(notice(order, "refunded"), postgres)
    async with api(postgres) as c:
        ledger = "/api/agent/activity"
        network = "/api/admin/team-network"
        agent_headers = auth(agent, "agent")
        assert (await c.get(network + "/snapshot", headers=agent_headers)).status_code == 401
        assert (await c.get(ledger + "/cursor", headers=auth(admin))).status_code == 401
        assert "nextCursor" not in (await c.get(ledger, headers=agent_headers)).json()
        first = (await c.get(ledger + "/cursor?pageSize=1", headers=agent_headers)).json()
        second = (
            await c.get(
                ledger + "/cursor",
                params={"cursor": first["nextCursor"], "page": 2, "pageSize": 1},
                headers=agent_headers,
            )
        ).json()
        assert [p["items"][0]["entryType"] for p in (first, second)] == ["refund", "commission"]
        for params in ({}, {"parentId": str(parent.id)}):
            original = (
                await c.get(network + "/details", params=params, headers=auth(admin))
            ).json()
            snapshot = (
                await c.get(network + "/snapshot", params=params, headers=auth(admin))
            ).json()
            assert snapshot.pop("rankVersion")
            assert snapshot == original
