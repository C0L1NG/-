"""Locked account operations, with atomic SQL updates and immutable movements."""

import uuid
from datetime import datetime
from decimal import Decimal
from functools import lru_cache

from sqlalchemy import bindparam, func, insert, literal, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .errors import APIError
from .models import PlatformWallet, Wallet, WalletMovement

ZERO = Decimal("0.00")


@lru_cache(maxsize=4)
def _posting_statement(platform: bool, refund: bool):
    """Source the immutable movement from the locked update, all in one round trip."""
    wallet = (PlatformWallet if platform else Wallet).__table__
    w = wallet.c
    movements = WalletMovement.__table__
    m = movements.c
    amount = bindparam("posting_amount", type_=m.amount.type)
    owner = bindparam("owner", type_=m.user_id.type)
    posted = func.coalesce(bindparam("posted", type_=m.created_at.type), func.now())
    locked = (
        select(w.id, w.balance, w.debt_balance, w.total_earned)
        .where(w.id == "platform" if platform else w.user_id == owner)
        .with_for_update()
        .cte("locked")
    )
    eligible = w.id == locked.c.id
    if refund:
        # Recover cash first. Previously withdrawn earnings become debt.
        eligible = eligible & (locked.c.total_earned >= amount)
        debit = func.least(amount, locked.c.balance)
        cash, earned, debt = -debit, -amount, amount - debit
    else:
        repayment = func.least(amount, locked.c.debt_balance)
        cash, earned, debt = amount - repayment, amount, -repayment
    moved = (
        update(wallet)
        .where(eligible)
        .values(
            balance=w.balance + cash,
            total_earned=w.total_earned + earned,
            debt_balance=w.debt_balance + debt,
            updated_at=posted,
        )
        .returning(cash.label("cash"), earned.label("earned"), debt.label("debt"))
        .cte("moved")
    )
    return (
        insert(movements)
        .from_select(
            [
                m.account_key,
                m.user_id,
                m.business_id,
                m.kind,
                m.amount,
                m.balance_delta,
                m.earned_delta,
                m.debt_delta,
                m.created_at,
            ],
            select(
                bindparam("account", type_=m.account_key.type),
                owner,
                bindparam("business", type_=m.business_id.type),
                literal("refund" if refund else "commission"),
                amount,
                moved.c.cash,
                moved.c.earned,
                moved.c.debt,
                posted,
            ),
        )
        .returning(m.id)
    )


async def move_account(
    session: AsyncSession,
    owner: uuid.UUID | None,
    business_id: str,
    kind: str,
    amount: Decimal,
    *,
    posted_at: datetime | None = None,
) -> None:
    if kind in ("commission", "refund"):
        result = await session.execute(
            _posting_statement(owner is None, kind == "refund"),
            {
                "account": str(owner) if owner else "platform",
                "owner": owner,
                "business": business_id,
                "posting_amount": amount,
                "posted": posted_at,
            },
        )
        if result.scalar_one_or_none() is None:
            # Preserve missing-wallet errors separately from insufficient earnings.
            await lock_account(session, owner)
            raise APIError(
                409,
                "ACCOUNT_RECONCILIATION_REQUIRED",
                "Commission history does not match wallet earnings",
            )
        return

    model = Wallet if owner is not None else PlatformWallet
    condition = Wallet.user_id == owner if owner is not None else PlatformWallet.id == "platform"
    account = await lock_account(session, owner)
    balance_delta = frozen_delta = earned_delta = debt_delta = ZERO
    if kind == "withdrawal_hold":
        if account.debt_balance > 0 or account.balance < amount:
            raise APIError(
                409,
                "INSUFFICIENT_BALANCE",
                "Available balance is insufficient or refund debt remains",
            )
        balance_delta, frozen_delta = -amount, amount
    elif kind == "withdrawal_paid":
        if account.frozen_balance < amount:
            raise APIError(409, "ACCOUNT_RECONCILIATION_REQUIRED")
        frozen_delta = -amount
    elif kind == "withdrawal_release":
        if account.frozen_balance < amount:
            raise APIError(409, "ACCOUNT_RECONCILIATION_REQUIRED")
        repayment = min(amount, account.debt_balance)
        balance_delta, frozen_delta, debt_delta = amount - repayment, -amount, -repayment
    else:
        raise ValueError("Unknown wallet operation")
    await session.execute(
        update(model)
        .where(condition)
        .values(
            balance=model.balance + balance_delta,
            frozen_balance=model.frozen_balance + frozen_delta,
            total_earned=model.total_earned + earned_delta,
            debt_balance=model.debt_balance + debt_delta,
            updated_at=posted_at if posted_at is not None else func.now(),
        )
    )
    session.add(
        WalletMovement(
            account_key=str(owner) if owner else "platform",
            user_id=owner,
            business_id=business_id,
            kind=kind,
            amount=amount,
            balance_delta=balance_delta,
            frozen_delta=frozen_delta,
            earned_delta=earned_delta,
            debt_delta=debt_delta,
            created_at=posted_at,
        )
    )


async def lock_account(session: AsyncSession, owner: uuid.UUID | None):
    model = Wallet if owner is not None else PlatformWallet
    condition = Wallet.user_id == owner if owner is not None else PlatformWallet.id == "platform"
    account = (
        await session.scalars(
            select(model)
            .where(condition)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if account is None:
        raise ValueError(
            f"Wallet for agent {owner} is missing" if owner else "Platform wallet is missing"
        )
    return account
