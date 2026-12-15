"""Shared read model for per-withdrawal evidence. Mutations lock the withdrawal first."""

from sqlalchemy import select

from ...errors import APIError
from ...models import LegacyWithdrawal, WalletMovement, Withdrawal, WithdrawalAction


def withdrawal_history_matches(
    item: Withdrawal, history: list[WithdrawalAction], legacy_status=None
) -> bool:
    """Pre-audit processing orders can have a first action that starts in processing."""
    if len(history) != item.version:
        return False
    if not history:
        if item.status == "pending":
            return legacy_status is None and all(
                value is None
                for value in (
                    item.claimed_by,
                    item.reviewed_by,
                    item.payout_reference,
                    item.failure_reference,
                    item.rejection_reason,
                )
            )
        if legacy_status != item.status:
            return False
        if item.status == "rejected":
            return not item.payout_reference and bool(item.rejection_reason)
        return (
            item.status in ("paid", "processing")
            and bool(item.claimed_by)
            and item.claimed_by == item.reviewed_by
            and not item.rejection_reason
            and not item.failure_reference
            and bool(item.payout_reference) == (item.status == "paid")
        )
    status = history[0].from_status
    claimant = None
    if status != (legacy_status or "pending"):
        return False
    if status == "processing":
        claimant = history[0].previous_claimant_id or history[0].actor_id
    for version, entry in enumerate(history, 1):
        if entry.version != version or entry.from_status != status:
            return False
        if entry.action != "takeover" and entry.previous_claimant_id is not None:
            return False
        if entry.action == "start" and status == "pending":
            claimant, status = entry.actor_id, "processing"
        elif entry.action == "takeover" and status == "processing":
            if (
                entry.previous_claimant_id != claimant
                or claimant == entry.actor_id
                or not entry.reason
                or not entry.reference
            ):
                return False
            claimant = entry.actor_id
        elif entry.action == "confirm" and status == "processing":
            if entry.actor_id != claimant or not entry.reference:
                return False
            status = "paid"
        elif entry.action == "reject" and status in ("pending", "processing"):
            if not entry.reason:
                return False
            if status == "processing" and (entry.actor_id != claimant or not entry.reference):
                return False
            status = "rejected"
        else:
            return False
        if entry.to_status != status:
            return False
    last = history[-1]
    return (
        item.status == status
        and item.reviewed_by == last.actor_id
        and item.claimed_by == claimant
        and item.payout_reference == (last.reference if status == "paid" else None)
        and item.failure_reference == (last.reference if status == "rejected" else None)
        and item.rejection_reason == (last.reason if status == "rejected" else None)
    )


def expected_movements(item):
    expected = {"withdrawal_hold": item.amount}
    if item.status == "paid":
        expected["withdrawal_paid"] = item.amount
    if item.status == "rejected":
        expected["withdrawal_release"] = item.amount
    return expected


async def inspect_evidence(session, item, history=None):
    legacy = await session.get(LegacyWithdrawal, item.id)
    if history is None:
        history = (
            await session.scalars(
                select(WithdrawalAction)
                .where(WithdrawalAction.withdrawal_id == item.id)
                .order_by(WithdrawalAction.version)
            )
        ).all()
    valid = withdrawal_history_matches(item, history, legacy.original_status if legacy else None)
    key = "platform" if item.account_scope == "platform" else str(item.user_id)
    movements = (
        await session.scalars(
            select(WalletMovement).where(
                WalletMovement.business_id == str(item.id), WalletMovement.kind.like("withdrawal_%")
            )
        )
    ).all()
    expected = expected_movements(item)
    matched = len(movements) == len(expected) and all(
        m.account_key == key
        and m.user_id == (None if item.account_scope == "platform" else item.user_id)
        and m.earned_delta == 0
        and (
            (m.kind == "withdrawal_hold" and m.balance_delta == -m.amount and m.debt_delta == 0)
            or (m.kind == "withdrawal_paid" and m.balance_delta == m.debt_delta == 0)
            or (
                m.kind == "withdrawal_release"
                and -m.amount <= m.debt_delta <= 0
                and m.balance_delta == m.amount + m.debt_delta
            )
        )
        and expected.get(m.kind) == m.amount
        and m.frozen_delta == (m.amount if m.kind == "withdrawal_hold" else -m.amount)
        for m in movements
    )
    return valid, matched, legacy is not None


async def require_consistent(session, item):
    valid, matched, _ = await inspect_evidence(session, item)
    if not valid or not matched:
        raise APIError(409, "ACCOUNT_RECONCILIATION_REQUIRED")
