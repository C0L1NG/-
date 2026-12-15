"""Versioned account identities. Existing withdrawals retain their original account."""

from sqlalchemy import case, func, select, update

from .errors import APIError
from .models import PayoutAccount, User, UserRole
from .security import verify_write_identity


def payout_scope(role):
    return "platform" if role == UserRole.ADMIN else "agent"


def pending_accounts_filter():
    return (PayoutAccount.status == "pending") & PayoutAccount.user_id.in_(
        select(User.id).where(
            PayoutAccount.account_scope
            == case((User.role == UserRole.ADMIN, "platform"), else_="agent")
        )
    )


async def save_payout_account(
    owner, provider, vault_reference, label, session_factory, *, identity=None
):
    async with session_factory() as session:
        async with session.begin():
            if identity is not None:
                await verify_write_identity(session, identity)
            user = await session.scalar(select(User).where(User.id == owner).with_for_update())
            scope = payout_scope(user.role)
            if provider == "wechat":
                if not user.wechat_open_id:
                    raise APIError(409, "WECHAT_IDENTITY_REQUIRED")
                reference, verified, label = user.wechat_open_id, True, "本人微信零钱"
            else:
                if not vault_reference:
                    raise APIError(
                        400,
                        "BANK_VAULT_REFERENCE_REQUIRED",
                        "Use a verified payment vault reference",
                    )
                reference, verified = vault_reference, False
            active = await session.scalar(
                select(PayoutAccount).where(
                    PayoutAccount.user_id == owner,
                    PayoutAccount.account_scope == scope,
                    PayoutAccount.provider == provider,
                    PayoutAccount.status == "active",
                )
            )
            if active and active.account_reference == reference:
                return active
            pending = await session.scalar(
                select(PayoutAccount).where(
                    PayoutAccount.user_id == owner,
                    PayoutAccount.account_scope == scope,
                    PayoutAccount.provider == provider,
                    PayoutAccount.status == "pending",
                )
            )
            if pending:
                if pending.account_reference != reference:
                    raise APIError(409, "PAYOUT_ACCOUNT_PENDING")
                return pending
            account = PayoutAccount(
                user_id=owner,
                account_scope=scope,
                provider=provider,
                account_reference=reference,
                label=label,
                verified=verified,
                status="active" if verified else "pending",
                replaces_id=active.id if active else None,
            )
            if verified and active:
                active.status = "retired"
                await session.flush()
            session.add(account)
            await session.flush()
            return account


async def decide_payout_account(
    account_id, admin, reference, session_factory, *, rejection=None, identity=None
):
    reference = reference.strip() if reference is not None else None
    if rejection is not None:
        rejection = rejection.strip()
        if not 1 <= len(rejection) <= 256:
            raise APIError(400, "REJECTION_REASON_REQUIRED")
    elif not (reference and 8 <= len(reference) <= 128):
        raise APIError(400, "VERIFICATION_REFERENCE_REQUIRED")
    async with session_factory() as session:
        async with session.begin():
            item = await session.get(PayoutAccount, account_id)
            if item is None:
                raise APIError(404, "PAYOUT_ACCOUNT_NOT_FOUND")
            if identity is not None:
                await verify_write_identity(session, identity, (item.user_id,))
            # All account creation/decisions serialize on the owner, then account.
            owner = await session.scalar(
                select(User).where(User.id == item.user_id).with_for_update()
            )
            account = await session.scalar(
                select(PayoutAccount)
                .where(PayoutAccount.id == account_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if account.account_scope != payout_scope(owner.role):
                raise APIError(409, "PAYOUT_ACCOUNT_CHANGED_RETRY")
            if account.status == "active" and not rejection:
                if account.verification_reference and account.verification_reference != reference:
                    raise APIError(409, "VERIFICATION_REFERENCE_CONFLICT")
                return account
            if account.status == "rejected" and rejection == account.rejection_reason:
                return account
            if account.status != "pending":
                raise APIError(409, "PAYOUT_ACCOUNT_NOT_PENDING")
            if rejection:
                account.status, account.rejection_reason = "rejected", rejection
                account.verified_by = admin
                account.decided_at = func.now()
                return account
            active = await session.scalar(
                select(PayoutAccount).where(
                    PayoutAccount.user_id == account.user_id,
                    PayoutAccount.account_scope == account.account_scope,
                    PayoutAccount.provider == account.provider,
                    PayoutAccount.status == "active",
                )
            )
            if (active.id if active else None) != account.replaces_id:
                raise APIError(409, "PAYOUT_ACCOUNT_CHANGED_RETRY")
            await session.execute(
                update(PayoutAccount)
                .where(
                    PayoutAccount.user_id == account.user_id,
                    PayoutAccount.account_scope == account.account_scope,
                    PayoutAccount.provider == account.provider,
                    PayoutAccount.status == "active",
                )
                .values(status="retired")
            )
            # Older pending proposals reference the superseded account. Close
            # them explicitly so a later submission can target the new version.
            await session.execute(
                update(PayoutAccount)
                .where(
                    PayoutAccount.user_id == account.user_id,
                    PayoutAccount.account_scope == account.account_scope,
                    PayoutAccount.provider == account.provider,
                    PayoutAccount.status == "pending",
                    PayoutAccount.id != account.id,
                )
                .values(
                    status="rejected",
                    rejection_reason="其他账户已核验生效，请重新提交变更",
                    verified_by=admin,
                    decided_at=func.now(),
                )
            )
            account.status, account.verified = "active", True
            account.verified_by, account.verification_reference = admin, reference
            account.decided_at = func.now()
            await session.flush()
            return account
