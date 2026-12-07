import asyncio
import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.commission import process_order_commission
from app.errors import APIError
from app.models import Order, User, UserRole, Wallet
from app.payments import PaymentNotice, accept_payment_notice, retry_payment_inbox
from app.reconciliation import reconcile
from app.routers.finance_orders import OrderBody, create_order
from app.security import Identity
from app.wallets import move_account


async def seller(factory):
    async with factory() as session, session.begin():
        user = User(referral_code=uuid.uuid4().hex)
        session.add(user)
        await session.flush()
        session.add(Wallet(user_id=user.id))
        return user


@pytest.mark.asyncio
async def test_early_refund_prevents_spendable_commission(postgres):
    user = await seller(postgres)
    order_id = uuid.uuid4()
    refund = PaymentNotice(
        provider="test",
        eventId="refund",
        orderId=order_id,
        type="refunded",
        transactionId="return",
        amount="250.00",
    )
    with pytest.raises(APIError, match="ORDER_NOT_FOUND"):
        await accept_payment_notice(refund, postgres)
    async with postgres() as session, session.begin():
        session.add(
            Order(
                id=order_id,
                order_no="early",
                customer_id="customer",
                promoter_id=user.id,
                total_amount=Decimal(250),
                profit_amount=Decimal(100),
            )
        )
    paid = PaymentNotice(
        provider="test",
        eventId="paid",
        orderId=order_id,
        type="paid",
        transactionId="purchase",
        amount="250.00",
    )
    result = await accept_payment_notice(paid, postgres)
    assert result["status"] == "refunded"
    await accept_payment_notice(refund, postgres)
    await retry_payment_inbox(postgres)
    async with postgres() as session:
        wallet = await session.scalar(select(Wallet).where(Wallet.user_id == user.id))
        assert wallet.balance == 0 and wallet.total_earned == 0
    assert await reconcile(postgres) == []


@pytest.mark.asyncio
async def test_manual_settlement_respects_precreation_refund(postgres):
    user = await seller(postgres)
    key = uuid.uuid4()
    with pytest.raises(APIError):
        await accept_payment_notice(
            PaymentNotice(
                provider="test",
                eventId="early",
                orderId=key,
                type="refunded",
                transactionId="return",
                amount="250.00",
            ),
            postgres,
        )
    async with postgres() as session, session.begin():
        session.add(
            Order(
                id=key,
                order_no="manual",
                customer_id="customer",
                promoter_id=user.id,
                total_amount=Decimal(250),
                profit_amount=Decimal(100),
                payment_status="paid",
            )
        )
    with pytest.raises(APIError, match="REFUND_REVIEW_REQUIRED"):
        await process_order_commission(str(key), postgres)


@pytest.mark.asyncio
async def test_concurrent_identical_order_requests_return_one_identity(postgres):
    user = await seller(postgres)
    body = OrderBody(
        orderNo="concurrent",
        customerId="customer",
        promoterId=user.id,
        totalAmount="250.00",
        profitAmount="100.00",
    )
    async with postgres() as session, session.begin():
        admin = User(role=UserRole.ADMIN)
        session.add(admin)
        await session.flush()
    identity = Identity(admin.id, admin.role, admin.token_version)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(session_factory=postgres)))
    results = await asyncio.gather(*(create_order(body, request, identity) for _ in range(8)))
    assert len({item["orderId"] for item in results}) == 1
    async with postgres() as session:
        assert await session.scalar(select(func.count()).select_from(Order)) == 1
    with pytest.raises(APIError, match="ORDER_NUMBER_CONFLICT"):
        await create_order(body.model_copy(update={"customerId": "different"}), request, identity)


@pytest.mark.asyncio
async def test_orphan_refund_is_reported(postgres):
    user = await seller(postgres)
    async with postgres() as session, session.begin():
        order = Order(
            order_no="orphan",
            customer_id="customer",
            promoter_id=user.id,
            total_amount=Decimal(250),
            profit_amount=Decimal(100),
            payment_status="paid",
        )
        session.add(order)
        await session.flush()
    await process_order_commission(str(order.id), postgres)
    async with postgres() as session, session.begin():
        await move_account(session, user.id, str(order.id), "refund", Decimal(10))
    assert any("refund business record missing" in item for item in await reconcile(postgres))


@pytest.mark.asyncio
async def test_rejected_account_is_not_a_pending_operation(postgres):
    from app.models import PayoutAccount, UserRole
    from app.payout_accounts import decide_payout_account
    from app.routers.finance_recovery import operations_summary

    user = await seller(postgres)
    async with postgres() as session, session.begin():
        admin = User(role=UserRole.ADMIN)
        account = PayoutAccount(
            user_id=user.id,
            provider="bank",
            account_reference="vault_review9",
            label="test",
            verified=False,
        )
        session.add_all([admin, account])
        await session.flush()
    await decide_payout_account(account.id, admin.id, None, postgres, rejection="invalid")
    async with postgres() as session:
        summary = await operations_summary(admin.id, session)
        assert summary["unverifiedAccounts"] == 0
