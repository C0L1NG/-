from decimal import Decimal

from sqlalchemy import String, case, cast, func, select

from ...models import LegacyWithdrawal, WalletMovement, Withdrawal, WithdrawalAction
from .evidence import expected_movements, withdrawal_history_matches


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
        legacy = dict(
            (
                await session.execute(
                    select(LegacyWithdrawal.withdrawal_id, LegacyWithdrawal.original_status).where(
                        LegacyWithdrawal.withdrawal_id.in_(ids)
                    )
                )
            ).all()
        )
        histories = {}
        for action in actions:
            histories.setdefault(action.withdrawal_id, []).append(action)
        for withdrawal, held, paid, released in batch:
            expected = tuple(
                expected_movements(withdrawal).get(k, Decimal(0))
                for k in ("withdrawal_hold", "withdrawal_paid", "withdrawal_release")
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
            if not withdrawal_history_matches(
                withdrawal, histories.get(withdrawal.id, []), legacy.get(withdrawal.id)
            ):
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
    from sqlalchemy import text

    from ..transfer.evidence import CONFLICT

    bad = await session.scalars(
        text(f"""
    WITH last AS (SELECT DISTINCT ON(withdrawal_id) * FROM payout_instructions ORDER BY withdrawal_id,version DESC)
    SELECT w.id FROM withdrawals w LEFT JOIN last i ON i.withdrawal_id=w.id
    LEFT JOIN transfer_jobs j ON j.withdrawal_id=w.id
    LEFT JOIN payout_reviews r ON r.withdrawal_id=w.id
    WHERE (i.merchant IS NULL) <> (j.withdrawal_id IS NULL)
    OR (i.withdrawal_id IS NOT NULL AND (r.withdrawal_id IS NULL OR i.amount<>w.amount OR i.account_id<>w.account_id
    OR i.reviewer=i.claimant OR i.reviewer IS NULL OR (i.version=1 AND (r.version<>0 OR r.reviewer_id<>i.reviewer))))
    OR (j.withdrawal_id IS NOT NULL AND ({CONFLICT} OR i.claimant IS DISTINCT FROM w.claimed_by OR i.merchant<>j.merchant OR i.app_id<>j.app_id
    OR w.version<>i.version+CASE WHEN j.state IN ('success','failed') THEN 1 ELSE 0 END
    OR CASE WHEN j.state='success' THEN w.status<>'paid' OR j.bill_no IS NULL OR j.bill_no IS DISTINCT FROM w.payout_reference
    WHEN j.state='failed' THEN w.status<>'rejected' OR j.bill_no IS NULL OR j.bill_no IS DISTINCT FROM w.failure_reference
    ELSE w.status<>'processing' OR (j.state IN ('queued','blocked') AND (j.attempts<>0 OR j.bill_no IS NOT NULL)) END))
    """)
    )
    discrepancies.extend(f"Withdrawal {wid}: transfer evidence mismatch" for wid in bad)
    return discrepancies


def case_kind(kind):
    return case((WalletMovement.kind == kind, WalletMovement.amount), else_=0)
