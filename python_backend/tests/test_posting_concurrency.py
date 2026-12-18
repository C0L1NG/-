"""Verify the actual PostgreSQL postings, including rollback after a late failure."""

import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import func, select, update
from test_financial_lifecycle import account, notice, seed

from app.errors import APIError
from app.models import (
    CommissionLog,
    Order,
    PaymentEvent,
    PaymentInbox,
    PaymentStatus,
    PlatformCommissionLog,
    PlatformWallet,
    Refund,
    SettlementStatus,
    Wallet,
    WalletMovement,
)
from app.payments import accept_payment_notice
from app.reconciliation import reconcile
from app.withdrawals import request_withdrawal, review_withdrawal

pytestmark = pytest.mark.asyncio


async def test_concurrent_credits_consume_partial_debt_once(postgres):
    seller, parent, first = await seed(postgres, has_parent=True)
    await accept_payment_notice(notice(first), postgres)
    destination = await account(postgres, seller.id)
    withdrawal = await request_withdrawal(
        seller.id, "agent", Decimal("13.37"), destination.id, "partial-debt", postgres
    )
    await review_withdrawal(withdrawal.id, seller.id, "start", None, postgres)
    await review_withdrawal(withdrawal.id, seller.id, "confirm", "provider-receipt", postgres)
    await accept_payment_notice(notice(first, "refunded"), postgres)

    orders = [
        Order(
            order_no=f"credit-{n}",
            customer_id="sample",
            promoter_id=seller.id,
            total_amount=Decimal("25.00"),
            profit_amount=Decimal("10.00"),
        )
        for n in range(8)
    ]
    async with postgres.begin() as session:
        session.add_all(orders)
    events = [notice(order) for order in orders]
    results = await asyncio.gather(
        *(accept_payment_notice(event, postgres) for event in events + events)
    )
    assert sum(r["status"] == "settled" for r in results) == 8
    assert sum(r["status"] == "already_processed" for r in results) == 8
    async with postgres() as session:
        wallets = {w.user_id: w for w in await session.scalars(select(Wallet))}
        agent = wallets[seller.id]
        assert (agent.balance, agent.debt_balance, agent.total_earned) == (
            Decimal("25.83"),
            0,
            Decimal("39.20"),
        )
        assert wallets[parent.id].balance == Decimal("16.80")
        assert (await session.get(PlatformWallet, "platform")).balance == Decimal("24.00")
        moves = (
            await session.scalars(
                select(WalletMovement).where(
                    WalletMovement.business_id.in_([str(o.id) for o in orders]),
                    WalletMovement.user_id == seller.id,
                )
            )
        ).all()
        assert len(moves) == 8
        assert sum(m.debt_delta for m in moves) == Decimal("-13.37")
        assert all(m.balance_delta - m.debt_delta == m.earned_delta for m in moves)
    assert await reconcile(postgres) == []


@pytest.mark.parametrize("kind", ["paid", "refunded"])
async def test_last_wallet_failure_rolls_back_earlier_postings_and_logs(postgres, kind):
    seller, parent, order = await seed(postgres, has_parent=True)
    early, last = sorted([seller.id, parent.id])
    refund = kind == "refunded"
    if refund:
        await accept_payment_notice(notice(order), postgres)
    async with postgres.begin() as session:
        if refund:
            # Only the final refund debit should fail, after the other two wallets.
            await session.execute(
                update(Wallet).where(Wallet.user_id == last).values(total_earned=0)
            )
        else:
            wallet = await session.scalar(select(Wallet).where(Wallet.user_id == last))
            await session.delete(wallet)
        original = await session.scalar(select(Wallet.balance).where(Wallet.user_id == early))
    event = notice(order, kind)
    with pytest.raises(
        APIError if refund else ValueError,
        match="ACCOUNT_RECONCILIATION_REQUIRED" if refund else f"Wallet for agent {last}",
    ):
        await accept_payment_notice(event, postgres)
    async with postgres() as session:
        row = await session.get(Order, order.id)
        assert row.payment_status == (PaymentStatus.PAID if refund else PaymentStatus.PENDING)
        assert row.settlement_status == (
            SettlementStatus.SETTLED if refund else SettlementStatus.PENDING
        )
        assert row.refund_pending == refund
        assert (await session.get(PlatformWallet, "platform")).balance == (30 if refund else 0)
        assert (
            await session.scalar(select(Wallet.balance).where(Wallet.user_id == early)) == original
        )
        # The migration creates a separate platform opening movement.
        moves = (
            await session.scalars(
                select(WalletMovement.kind).where(WalletMovement.business_id == str(order.id))
            )
        ).all()
        assert moves == (["commission"] * 3 if refund else [])
        for model, count in [
            (PaymentEvent, 1),
            (CommissionLog, 2),
            (PlatformCommissionLog, 1),
            (Refund, 0),
        ]:
            assert await session.scalar(select(func.count()).select_from(model)) == (
                count if refund else 0
            )
        assert (
            await session.scalar(
                select(PaymentInbox.status).where(PaymentInbox.event_id == event.eventId)
            )
            == "failed"
        )
