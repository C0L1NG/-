"""Paginated nodes with server-side whole-team totals; children load on demand."""

from sqlalchemy import String, cast, func, null, or_, select

from ..commission import money
from ..models import (
    User,
    UserRole,
    Wallet,
)
from .performance import promoter_performance


async def network_page(
    session, parent_id, page, page_size, window, query, *, detailed=False, snapshot=False
):
    filters = [
        User.role == UserRole.AGENT,
        User.parent_id == parent_id if parent_id else User.parent_id.is_(None),
    ]
    if query:
        escaped = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        filters.append(
            or_(
                User.display_name.ilike(f"%{escaped}%", escape="\\"),
                User.referral_code.ilike(f"%{escaped}%", escape="\\"),
            )
        )
    performance, platform_performance, mentor_performance = promoter_performance(window)
    base = (
        select(User, Wallet.balance, Wallet.total_earned)
        .outerjoin(Wallet, Wallet.user_id == User.id)
        .where(*filters)
    )
    if parent_id:
        # Strict two-level network. Children have no descendants to aggregate.
        base = base.add_columns(null(), null())
    else:
        team_gmv, team_platform, _ = promoter_performance(window, by_team=True)
        base = (
            base.add_columns(team_gmv.c.amount, team_platform.c.amount)
            .outerjoin(team_gmv, team_gmv.c.owner == User.id)
            .outerjoin(team_platform, team_platform.c.owner == User.id)
        )
    total = await session.scalar(select(func.count()).select_from(User).where(*filters)) or 0
    order = (
        [func.coalesce(team_platform.c.amount, 0).desc(), User.id]
        if not parent_id
        else [User.created_at, User.id]
    )
    if snapshot:
        # Ordered membership fingerprint, computed in the page SELECT to avoid a race.
        ranking = func.string_agg(cast(User.id, String), ",").over(
            order_by=order, rows=(None, None)
        )
        base = base.add_columns(func.md5(ranking))
    rows = (
        await session.execute(base.order_by(*order).offset((page - 1) * page_size).limit(page_size))
    ).all()
    historical = {}
    if snapshot:
        historical["rankVersion"] = rows[0][-1] if rows else "empty"
        rows = [r[:-1] for r in rows]
    if detailed and not parent_id and not query:
        # Later binding removes former roots from the tree. Keep their old
        # unparented orders (including subsequent reversals) in a separate bucket.
        def independent(events):
            return (
                select(func.sum(events.c.amount))
                .join(User, User.id == events.c.owner)
                .where(User.parent_id.is_not(None))
                .scalar_subquery()
            )

        previous_gmv, previous_platform = (
            await session.execute(select(independent(team_gmv), independent(team_platform)))
        ).one()
        historical = {
            **historical,
            "independentGmv": money(previous_gmv),
            "independentPlatformContribution": money(previous_platform),
        }
    ids = [user.id for user, *_ in rows]
    if not ids:
        return {
            **historical,
            "items": [],
            "page": page,
            "pageSize": page_size,
            "total": total,
            "totalPages": (total + page_size - 1) // page_size,
        }
    orders = {
        owner: (gmv, count)
        for owner, gmv, count in (
            await session.execute(select(performance).where(performance.c.owner.in_(ids)))
        ).all()
    }
    platform = dict(
        (
            await session.execute(
                select(platform_performance).where(platform_performance.c.owner.in_(ids))
            )
        ).all()
    )
    mentor = dict(
        (
            await session.execute(
                select(mentor_performance).where(mentor_performance.c.owner.in_(ids))
            )
        ).all()
    )
    sizes = (
        {}
        if parent_id
        else dict(
            (
                await session.execute(
                    select(User.parent_id, func.count())
                    .where(User.parent_id.in_(ids))
                    .group_by(User.parent_id)
                )
            ).all()
        )
    )
    return {
        "page": page,
        "pageSize": page_size,
        "total": total,
        "totalPages": (total + page_size - 1) // page_size,
        **historical,
        "items": [
            {
                "id": str(user.id),
                "displayName": user.display_name or "未命名代理",
                "referralCode": user.referral_code,
                "balance": money(balance),
                **({"walletAvailable": balance is not None} if detailed else {}),
                "totalEarned": money(earned),
                "ownGmv": money(orders.get(user.id, (0, 0))[0]),
                "ownOrderCount": orders.get(user.id, (0, 0))[1],
                "platformContribution": money(platform.get(user.id)),
                "mentorPaidUp": money(mentor.get(user.id)),
                "teamSize": sizes.get(user.id, 0),
                "children": [],
                "teamGmv": money(gmv if not parent_id else orders.get(user.id, (0, 0))[0]),
                "teamPlatformContribution": money(
                    contribution if not parent_id else platform.get(user.id)
                ),
            }
            for user, balance, earned, gmv, contribution in rows
        ],
    }
