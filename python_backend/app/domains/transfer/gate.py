"""A boot invalidates every replica's release. Unknown channel outcomes remain queryable."""

import hashlib
import json
from pathlib import Path

from sqlalchemy import select, text

from ...errors import APIError
from ...models import OperatorAudit, User, UserRole
from ...security import verify_write_identity

RUNTIME = Path("/tmp/folio-runtime.json")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


async def state(db, lock=""):
    statement = """SELECT *, coalesce(first_at > clock_timestamp()-interval '15 minutes' ,false) AS current_pair,coalesce(heartbeat > clock_timestamp()-interval '5 minutes',false) AS fresh
                   FROM payout_gate WHERE singleton"""
    return (await db.execute(text(statement + lock))).mappings().one()


async def reset(factory, fingerprint):
    async with factory.begin() as db:
        await db.execute(
            text("""UPDATE payout_gate SET epoch=gen_random_uuid(),fingerprint=:f,
            revision=NULL,snapshot=NULL,prepared_at=NULL,heartbeat=NULL,
            first_admin=NULL,second_admin=NULL"""),
            dict(f=fingerprint),
        )


async def version(db, user):
    return await db.scalar(select(User.__table__.c.approval_version).where(User.id == user.id))


async def operators_valid(db, gate):
    if not gate.second_admin or not gate.first_admin:
        return False
    rows = await db.execute(
        select(User.id, User.__table__.c.approval_version)
        .where(
            User.id.in_([gate.first_admin, gate.second_admin]),
            User.is_active.is_(True),
            User.role == UserRole.ADMIN,
        )
        .order_by(User.id)
        .with_for_update(read=True)
    )
    return dict(rows.all()) == {
        gate.first_admin: gate.first_version,
        gate.second_admin: gate.second_version,
    }


async def permitted(db, merchant, gate):
    if not merchant.transfer:
        return False
    if await db.scalar(
        text(
            "SELECT EXISTS(SELECT FROM reconciliation_cases WHERE status<>'resolved' AND detail LIKE '%transfer evidence mismatch')"
        )
    ):
        return False
    if not gate.fresh or not gate.revision or not gate.snapshot:
        return False
    if gate.fingerprint != merchant.fingerprint or not await operators_valid(db, gate):
        return False
    try:
        return digest(Path(merchant.config_path).read_bytes()) == gate.fingerprint
    except OSError:
        return False


async def control(factory, identity, action, epoch):
    async with factory.begin() as db:
        await verify_write_identity(db, identity)
        gate = await state(db, " FOR UPDATE")
        if action == "pause":
            await db.execute(
                text("""UPDATE payout_gate SET first_admin=NULL, second_admin=NULL,
                heartbeat=NULL,revision=NULL,snapshot=NULL,prepared_at=NULL,epoch=gen_random_uuid()""")
            )
        elif action == "approve":
            if epoch != gate.epoch or not gate.fresh or not gate.revision or gate.second_admin:
                raise APIError(409, "READINESS_REQUIRED")
            if gate.first_admin and not gate.current_pair:
                raise APIError(409, "READINESS_REQUIRED")
            if gate.first_admin == identity.user_id:
                raise APIError(409, "SECOND_REVIEWER_REQUIRED")
            user = await db.get(User, identity.user_id)
            if gate.first_admin:
                prior = await db.get(User, gate.first_admin, with_for_update={"read": True})
                if (
                    not prior.is_active
                    or prior.role != UserRole.ADMIN
                    or await version(db, prior) != gate.first_version
                ):
                    raise APIError(409, "APPROVAL_INACTIVE")
                statement = "UPDATE payout_gate SET second_admin=:actor,second_version=:v"
            else:
                statement = "UPDATE payout_gate SET first_at=clock_timestamp(),first_admin=:actor,first_version=:v"
            await db.execute(text(statement), dict(actor=user.id, v=await version(db, user)))
        if action != "status":
            db.add(
                OperatorAudit(
                    operation="dispatch." + action,
                    actor_id=identity.user_id,
                    target=gate.epoch,
                    status=200,
                )
            )
        gate = await state(db)
        return dict(
            epoch=gate.epoch,
            revision=gate.revision,
            snapshot=gate.snapshot,
            preparedAt=gate.prepared_at,
            ready=bool(
                gate.revision
                and gate.fresh
                and (not gate.first_admin or gate.second_admin or gate.current_pair)
            ),
            firstApproved=bool(gate.first_admin),
            enabled=bool(gate.fresh and await operators_valid(db, gate)),
        )


async def record(db, item, reviewer, claimant, merchant, version):
    gate = await state(db, " FOR SHARE")
    await db.execute(
        text("""INSERT INTO payout_instructions
        (withdrawal_id,version,reviewer,claimant,amount,account_id,merchant,app_id,
         epoch,fingerprint,reviewer_version,claimant_version)
        SELECT :wid,:version,r.id,c.id,:amount,:account,:merchant,:app,
               :epoch,:fingerprint,r.approval_version,c.approval_version
        FROM users c LEFT JOIN users r ON r.id=:reviewer WHERE c.id=:claimant"""),
        dict(
            wid=item.id,
            version=version,
            reviewer=reviewer,
            claimant=claimant,
            amount=item.amount,
            account=item.account_id,
            merchant=merchant.wx.merchant_id if merchant else None,
            app=merchant.wx.app_id if merchant else None,
            epoch=gate.epoch,
            fingerprint=gate.fingerprint,
        ),
    )


async def instruction(db, wid):
    return (
        (
            await db.execute(
                text("""SELECT * FROM payout_instructions WHERE withdrawal_id=:id
        ORDER BY version DESC LIMIT 1"""),
                dict(id=wid),
            )
        )
        .mappings()
        .first()
    )


async def publish_boot(factory, settings, raw, merchant):
    fingerprint = digest(raw)
    if merchant:
        merchant.fingerprint = fingerprint
    if settings.production:
        await reset(factory, fingerprint)
        RUNTIME.write_text(
            json.dumps(
                dict(
                    tenant=settings.tenant_id,
                    fingerprint=fingerprint,
                    automatic=bool(merchant and merchant.transfer),
                )
            )
        )
