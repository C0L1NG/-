from decimal import Decimal

from sqlalchemy import String, case, cast, exists, func, literal, or_, select, text, union_all
from sqlalchemy.orm import aliased

from .commission import calculate_order_commission
from .models import (
    CommissionLog,
    CommissionRole,
    Order,
    PaymentStatus,
    PlatformCommissionLog,
    PlatformWallet,
    Refund,
    SettlementStatus,
    User,
    UserRole,
    Wallet,
    WalletMovement,
    Withdrawal,
    WithdrawalAction,
)
from .withdrawals import withdrawal_history_matches


async def reconcile(session_factory, *, with_observed_at=False):
    """Account and business checks must share the same read-only database snapshot."""
    discrepancies = []
    async with session_factory() as session:
        async with session.begin():
            await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            observed_at = await session.scalar(text("SELECT clock_timestamp()"))
            for check in (
                _check_account_totals,
                _check_movement_integrity,
                _check_withdrawal_states,
                _check_order_allocations,
                _check_commission_movements,
            ):
                discrepancies.extend(await check(session))
    return (observed_at, discrepancies) if with_observed_at else discrepancies


async def _check_commission_movements(session):
    """Check both directions; balanced wallets alone cannot prove correct allocation."""
    expected = union_all(
        select(
            cast(CommissionLog.order_id, String).label("business_id"),
            cast(CommissionLog.recipient_id, String).label("account_key"),
            CommissionLog.commission_amount.label("amount"),
            CommissionLog.created_at.label("created_at"),
        ),
        select(
            cast(PlatformCommissionLog.order_id, String),
            literal("platform"),
            PlatformCommissionLog.commission_amount,
            PlatformCommissionLog.created_at,
        ),
    ).subquery()
    actual = select(WalletMovement).where(WalletMovement.kind == "commission").subquery()
    opening = (
        select(WalletMovement.account_key, func.max(WalletMovement.created_at).label("cutoff"))
        .where(WalletMovement.kind == "opening")
        .group_by(WalletMovement.account_key)
        .subquery()
    )
    matches = (expected.c.business_id == actual.c.business_id) & (
        expected.c.account_key == actual.c.account_key
    )
    missing_or_wrong = (
        select(expected.c.business_id, expected.c.account_key, actual.c.id)
        .select_from(
            expected.outerjoin(actual, matches).outerjoin(
                opening, opening.c.account_key == expected.c.account_key
            )
        )
        .where(
            or_(
                (actual.c.id.is_(None))
                & (opening.c.cutoff.is_(None) | (expected.c.created_at > opening.c.cutoff)),
                actual.c.amount != expected.c.amount,
            )
        )
    )
    issues = []
    async for business, account, movement_id in await session.stream(
        missing_or_wrong.execution_options(yield_per=500)
    ):
        detail = (
            "missing commission movement"
            if movement_id is None
            else "commission movement amount differs"
        )
        issues.append(f"Order {business}, account {account}: {detail}")
    extra = (
        select(actual.c.business_id, actual.c.account_key)
        .select_from(actual.outerjoin(expected, matches))
        .where(expected.c.business_id.is_(None))
    )
    async for business, account in await session.stream(extra.execution_options(yield_per=500)):
        issues.append(f"Order {business}, account {account}: unexpected commission movement")
    return issues


async def _check_account_totals(session):
    discrepancies = []
    totals = (
        await session.execute(
            select(
                WalletMovement.account_key,
                func.sum(WalletMovement.balance_delta),
                func.sum(WalletMovement.frozen_delta),
                func.sum(WalletMovement.earned_delta),
                func.sum(WalletMovement.debt_delta),
            ).group_by(WalletMovement.account_key)
        )
    ).all()
    by_account = {key: tuple(values) for key, *values in totals}
    wallets = (await session.scalars(select(Wallet))).all()
    platform = await session.get(PlatformWallet, "platform")
    for account in [*wallets, platform]:
        if account is None:
            discrepancies.append("Platform wallet missing")
            continue
        key = str(account.user_id) if isinstance(account, Wallet) else "platform"
        actual = (
            account.balance,
            account.frozen_balance,
            account.total_earned,
            account.debt_balance,
        )
        if actual != by_account.get(key, (Decimal(0),) * 4):
            discrepancies.append(f"Account {key}: wallet balances differ from immutable movements")
    actual_keys = {str(wallet.user_id) for wallet in wallets} | (
        {"platform"} if platform else set()
    )
    discrepancies.extend(
        f"Account {key}: movements exist without a wallet"
        for key in by_account.keys() - actual_keys
    )
    missing = await session.scalars(
        select(User.id)
        .outerjoin(Wallet, Wallet.user_id == User.id)
        .where(User.role == UserRole.AGENT, Wallet.id.is_(None))
        .order_by(User.id)
    )
    discrepancies.extend(
        f"Account {owner}: agent wallet missing"
        for owner in missing
        if str(owner) not in by_account
    )
    return discrepancies


async def _check_movement_integrity(session):
    discrepancies = []
    shaped = (
        await session.scalars(
            select(WalletMovement.id).where(
                (
                    (WalletMovement.kind == "withdrawal_hold")
                    & (
                        (WalletMovement.balance_delta != -WalletMovement.amount)
                        | (WalletMovement.frozen_delta != WalletMovement.amount)
                        | (WalletMovement.earned_delta != 0)
                        | (WalletMovement.debt_delta != 0)
                    )
                )
                | (
                    (WalletMovement.kind == "withdrawal_paid")
                    & (
                        (WalletMovement.balance_delta != 0)
                        | (WalletMovement.frozen_delta != -WalletMovement.amount)
                        | (WalletMovement.earned_delta != 0)
                        | (WalletMovement.debt_delta != 0)
                    )
                )
                | (
                    (WalletMovement.kind == "withdrawal_release")
                    & (
                        (
                            WalletMovement.balance_delta - WalletMovement.debt_delta
                            != WalletMovement.amount
                        )
                        | (WalletMovement.frozen_delta != -WalletMovement.amount)
                        | (WalletMovement.earned_delta != 0)
                        | (WalletMovement.debt_delta > 0)
                    )
                )
                | (
                    (WalletMovement.kind == "commission")
                    & (
                        (
                            WalletMovement.balance_delta - WalletMovement.debt_delta
                            != WalletMovement.amount
                        )
                        | (WalletMovement.earned_delta != WalletMovement.amount)
                        | (WalletMovement.frozen_delta != 0)
                        | (WalletMovement.debt_delta > 0)
                    )
                )
                | (
                    (WalletMovement.kind == "refund")
                    & (
                        (
                            WalletMovement.balance_delta - WalletMovement.debt_delta
                            != -WalletMovement.amount
                        )
                        | (WalletMovement.earned_delta != -WalletMovement.amount)
                        | (WalletMovement.frozen_delta != 0)
                        | (WalletMovement.debt_delta < 0)
                    )
                )
            )
        )
    ).all()
    discrepancies.extend(f"Movement {key}: deltas differ from business operation" for key in shaped)
    orphaned = (
        await session.scalars(
            select(WalletMovement.id).where(
                (
                    (WalletMovement.kind.in_(["commission", "refund"]))
                    & ~exists(
                        select(Order.id).where(cast(Order.id, String) == WalletMovement.business_id)
                    )
                )
                | (
                    (WalletMovement.kind.like("withdrawal_%"))
                    & ~exists(
                        select(Withdrawal.id).where(
                            cast(Withdrawal.id, String) == WalletMovement.business_id
                        )
                    )
                )
                | (
                    (WalletMovement.user_id.is_not(None))
                    & (WalletMovement.account_key != cast(WalletMovement.user_id, String))
                )
                | ((WalletMovement.user_id.is_(None)) & (WalletMovement.account_key != "platform"))
            )
        )
    ).all()
    orphan_refunds = await session.scalars(
        select(WalletMovement.id).where(
            WalletMovement.kind == "refund",
            ~exists(
                select(Refund.id).where(cast(Refund.order_id, String) == WalletMovement.business_id)
            ),
        )
    )
    discrepancies.extend(
        f"Movement {key}: refund business record missing" for key in orphan_refunds
    )
    discrepancies.extend(
        f"Movement {key}: orphaned business or wrong account identity" for key in orphaned
    )
    return discrepancies


async def _check_withdrawal_states(session):
    discrepancies = []
    # Business states must agree with immutable money movements, not only totals.
    movement = (
        select(
            WalletMovement.business_id,
            WalletMovement.account_key,
            func.sum(case_kind("withdrawal_hold")).label("held"),
            func.sum(case_kind("withdrawal_paid")).label("paid"),
            func.sum(case_kind("withdrawal_release")).label("released"),
        )
        .where(WalletMovement.kind.like("withdrawal_%"))
        .group_by(WalletMovement.business_id, WalletMovement.account_key)
        .subquery()
    )
    statement = (
        select(Withdrawal, movement.c.held, movement.c.paid, movement.c.released)
        .outerjoin(
            movement,
            (movement.c.business_id == cast(Withdrawal.id, String))
            & (
                movement.c.account_key
                == case(
                    (Withdrawal.account_scope == "platform", "platform"),
                    else_=cast(Withdrawal.user_id, String),
                )
            ),
        )
        .order_by(Withdrawal.id)
        .execution_options(yield_per=500)
    )
    rows = await session.stream(statement)
    async for batch in rows.partitions(500):
        ids = [row[0].id for row in batch]
        actions = await session.scalars(
            select(WithdrawalAction)
            .where(WithdrawalAction.withdrawal_id.in_(ids))
            .order_by(WithdrawalAction.withdrawal_id, WithdrawalAction.version)
        )
        histories = {}
        for action in actions:
            histories.setdefault(action.withdrawal_id, []).append(action)
        for withdrawal, held, paid, released in batch:
            expected = (
                withdrawal.amount,
                withdrawal.amount if withdrawal.status == "paid" else Decimal(0),
                withdrawal.amount if withdrawal.status == "rejected" else Decimal(0),
            )
            if tuple(value or Decimal(0) for value in (held, paid, released)) != expected:
                discrepancies.append(
                    f"Withdrawal {withdrawal.id}: status differs from hold/paid/release movements"
                )
            if withdrawal.status == "processing" and not withdrawal.claimed_by:
                discrepancies.append(f"Withdrawal {withdrawal.id}: processing has no claimant")
            if withdrawal.status == "paid" and not withdrawal.payout_reference:
                discrepancies.append(
                    f"Withdrawal {withdrawal.id}: paid has no successful channel receipt"
                )
            if not withdrawal_history_matches(withdrawal, histories.get(withdrawal.id, [])):
                discrepancies.append(
                    f"Withdrawal {withdrawal.id}: immutable history differs from state, claimant or receipt"
                )
    wrong_withdrawal_accounts = (
        await session.scalars(
            select(WalletMovement.id)
            .join(Withdrawal, cast(Withdrawal.id, String) == WalletMovement.business_id)
            .where(
                WalletMovement.kind.like("withdrawal_%"),
                WalletMovement.account_key
                != case(
                    (Withdrawal.account_scope == "platform", "platform"),
                    else_=cast(Withdrawal.user_id, String),
                ),
            )
        )
    ).all()
    discrepancies.extend(
        f"Movement {key}: withdrawal uses the wrong account" for key in wrong_withdrawal_accounts
    )
    return discrepancies


async def _check_order_allocations(session):
    discrepancies = []
    legacy_refunds = (
        await session.scalars(
            select(Order.id)
            .outerjoin(Refund, Refund.order_id == Order.id)
            .where(Order.payment_status == PaymentStatus.REFUNDED, Refund.id.is_(None))
        )
    ).all()
    discrepancies.extend(
        f"Order {key}: legacy refund needs opening-balance/channel reconciliation"
        for key in legacy_refunds
    )
    agent_totals = (
        select(
            CommissionLog.order_id,
            func.sum(CommissionLog.commission_amount).label("amount"),
        )
        .group_by(CommissionLog.order_id)
        .subquery()
    )
    allocated = Order.settled_at.is_not(None) | (
        Order.settlement_status == SettlementStatus.SETTLED
    )
    broken = (
        await session.scalars(
            select(Order.id)
            .outerjoin(agent_totals, agent_totals.c.order_id == Order.id)
            .outerjoin(PlatformCommissionLog, PlatformCommissionLog.order_id == Order.id)
            .where(
                allocated,
                (agent_totals.c.amount.is_(None))
                | (PlatformCommissionLog.commission_amount.is_(None))
                | (
                    Order.profit_amount
                    != agent_totals.c.amount + PlatformCommissionLog.commission_amount
                ),
            )
        )
    ).all()
    discrepancies.extend(
        f"Order {key}: commission allocations do not conserve profit" for key in broken
    )
    own, parent = aliased(CommissionLog), aliased(CommissionLog)
    rows = await session.stream(
        select(Order, PlatformCommissionLog, own, parent, Refund)
        .outerjoin(PlatformCommissionLog, PlatformCommissionLog.order_id == Order.id)
        .outerjoin(own, (own.order_id == Order.id) & (own.role_type == CommissionRole.PROMOTER))
        .outerjoin(
            parent,
            (parent.order_id == Order.id) & (parent.role_type == CommissionRole.PARENT),
        )
        .outerjoin(Refund, Refund.order_id == Order.id)
        .where(
            allocated
            | Refund.id.is_not(None)
            | (Order.settlement_status == SettlementStatus.REVERSED)
            | PlatformCommissionLog.id.is_not(None)
            | own.id.is_not(None)
            | parent.id.is_not(None)
        )
        .execution_options(yield_per=500)
    )
    async for batch in rows.partitions(500):
        ids = [str(row[0].id) for row in batch if row[4] is not None]
        refund_entries = (
            (
                await session.scalars(
                    select(WalletMovement).where(
                        WalletMovement.kind == "refund", WalletMovement.business_id.in_(ids)
                    )
                )
            ).all()
            if ids
            else []
        )
        refunds_by_order = {}
        for entry in refund_entries:
            refunds_by_order.setdefault(entry.business_id, {})[entry.account_key] = entry.amount
        for order, platform_log, promoter_log, parent_log, refund in batch:
            posted = any(row is not None for row in (platform_log, promoter_log, parent_log))
            settled = order.settlement_status == SettlementStatus.SETTLED
            reversed_order = order.settlement_status == SettlementStatus.REVERSED
            if (
                (settled and order.payment_status != PaymentStatus.PAID)
                or (reversed_order != (refund is not None))
                or (refund is not None and order.payment_status != PaymentStatus.REFUNDED)
                or (posted != (order.settled_at is not None))
                or (settled and not posted)
                or (posted and not (settled or reversed_order))
            ):
                discrepancies.append(
                    f"Order {order.id}: settlement state differs from accounting records"
                )
            if posted or settled or order.settled_at is not None:
                split = calculate_order_commission(
                    order.profit_amount, order.attribution_parent_id is not None
                )
                correct = platform_log is not None and promoter_log is not None
                correct = (
                    correct
                    and platform_log.rate == Decimal("0.30")
                    and platform_log.commission_amount == split.platform_amount
                )
                correct = (
                    correct
                    and promoter_log.recipient_id == order.promoter_id
                    and promoter_log.commission_amount == split.promoter_amount
                    and promoter_log.rate
                    == (Decimal("0.49") if order.attribution_parent_id else Decimal("0.70"))
                )
                if order.attribution_parent_id:
                    correct = (
                        correct
                        and parent_log is not None
                        and parent_log.recipient_id == order.attribution_parent_id
                        and parent_log.commission_amount == split.parent_amount
                        and parent_log.rate == Decimal("0.21")
                    )
                else:
                    correct = correct and parent_log is None
                if not correct:
                    discrepancies.append(
                        f"Order {order.id}: beneficiaries/rates differ from locked attribution"
                    )
            if refund:
                expected_platform = platform_log.commission_amount if platform_log else Decimal(0)
                expected_agents = sum(
                    (log.commission_amount for log in (promoter_log, parent_log) if log),
                    Decimal(0),
                )
                if (refund.total_amount, refund.platform_amount, refund.agent_amount) != (
                    order.total_amount,
                    expected_platform,
                    expected_agents,
                ) or order.payment_status != PaymentStatus.REFUNDED:
                    discrepancies.append(
                        f"Order {order.id}: refund record differs from original allocations"
                    )
                actual_refunds = refunds_by_order.get(str(order.id), {})
                expected_refunds = {
                    str(log.recipient_id): log.commission_amount
                    for log in (promoter_log, parent_log)
                    if log
                }
                if platform_log:
                    expected_refunds["platform"] = platform_log.commission_amount
                if actual_refunds != expected_refunds:
                    discrepancies.append(
                        f"Order {order.id}: refund movements differ from original beneficiaries"
                    )
    return discrepancies


def case_kind(kind):
    return case((WalletMovement.kind == kind, WalletMovement.amount), else_=0)
