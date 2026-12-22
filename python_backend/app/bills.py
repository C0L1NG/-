"""Read-only direct merchant statement comparison. Never post funds from a daily file."""

import csv
import hashlib
import io
import json
import uuid
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import text

from .db import begin_read_snapshot
from .errors import APIError

CST = timezone(timedelta(hours=8))


def parse_statement(raw, wx):
    rows = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
    fields = next(rows)
    if len(fields) != len(set(fields)):
        raise ValueError
    seen = {}
    for row in rows:
        if row[0] == "总交易单数":
            if int(next(rows)[0].removeprefix("`")) != len(seen) or any(rows):
                raise ValueError
            return seen
        entry = dict(zip(fields, (v.removeprefix("`") for v in row), strict=True))
        if (
            entry["公众账号ID"] != wx.app_id
            or entry["商户号"] != wx.merchant_id
            or entry["货币种类"] != "CNY"
            or entry["交易状态"] not in ("SUCCESS", "REFUND")
        ):
            raise ValueError
        refund = entry["交易状态"] == "REFUND"
        ref = entry["微信退款单号" if refund else "微信订单号"]
        key = (refund, entry["商户订单号"], "wechatpay:" + ref)
        value = Decimal(entry["申请退款金额" if refund else "订单金额"])
        if not ref or key in seen or not value.is_finite() or value <= 0:
            raise ValueError
        seen[key] = (value, not refund or entry["退款状态"] == "SUCCESS")
    raise ValueError


async def compare(factory, merchant, day):
    if not 1 <= (datetime.now(CST).date() - day).days <= 90:
        raise APIError(400, "INVALID_BILL_DAY")
    raw = await merchant.statement(day)
    try:
        remote = parse_statement(raw, merchant.wx)
    except (StopIteration, InvalidOperation, ValueError, csv.Error, KeyError, IndexError):
        raise APIError(502, "INVALID_TRADE_BILL") from None
    start = datetime.combine(day, time.min, CST)
    end = start + timedelta(days=1)
    async with factory() as db:
        await begin_read_snapshot(db)
        rows = await db.execute(
            text("""
            WITH local AS (
                SELECT false AS refund,id,order_no,payment_reference,total_amount,paid_at AS posted FROM orders
                UNION ALL SELECT true,o.id,o.order_no,r.payment_reference,r.total_amount,r.created_at
                FROM refunds r JOIN orders o ON o.id=r.order_id)
            SELECT l.refund,l.order_no,l.payment_reference,l.total_amount,
                coalesce(c.occurred_at,l.posted) BETWEEN :start AND :end
                AND coalesce(c.occurred_at,l.posted)<:end AS same_day
            FROM local l LEFT JOIN channel_times c ON c.reference=l.payment_reference AND c.refund=l.refund AND c.order_id=l.id
            WHERE l.payment_reference LIKE 'wechatpay:%' AND
             ((coalesce(c.occurred_at,l.posted)>=:start AND coalesce(c.occurred_at,l.posted)<:end)
                OR l.payment_reference=ANY(CAST(:refs AS text[])))"""),
            dict(start=start, end=end, refs=[k[2] for k in remote]),
        )
        local = {(refund, no, ref): (amount, same) for refund, no, ref, amount, same in rows}
    differences = []
    for k in sorted(remote.keys() | local.keys()):
        if k not in remote:
            reason = "LOCAL_ONLY"
        elif not remote[k][1]:
            reason = "REFUND_REVIEW"
        elif k not in local:
            reason = "CHANNEL_ONLY"
        elif remote[k][0] != local[k][0]:
            reason = "AMOUNT"
        elif not local[k][1]:
            reason = "TIME_DIFFERENCE"
        else:
            continue
        key = json.dumps(
            [
                merchant.wx.merchant_id,
                merchant.wx.app_id,
                day.isoformat(),
                k,
                reason,
                [format(x[0], ".2f") if x else None for x in (remote.get(k), local.get(k))],
            ]
        )
        differences.append(
            dict(
                orderNo=k[1],
                refund=k[0],
                reason=reason,
                caseId=hashlib.sha256(key.encode()).hexdigest(),
            )
        )
    report = uuid.uuid4()
    async with factory.begin() as db:
        await db.execute(
            text("""INSERT INTO bill_reports(id,day,merchant,app_id,channel_count,local_count,differences)
        VALUES(:id,:day,:merchant,:app,:rc,:lc,CAST(:items AS jsonb))"""),
            dict(
                id=report,
                day=day,
                merchant=merchant.wx.merchant_id,
                app=merchant.wx.app_id,
                rc=len(remote),
                lc=sum(int(v[1]) for v in local.values()),
                items=json.dumps(differences),
            ),
        )
    return await read_report(factory, merchant, report, 1)


async def read_report(
    factory, merchant, report, page, identity=None, position=None, stage=None, note=None
):
    from .security import verify_write_identity

    async with factory.begin() as db:
        if stage:
            await verify_write_identity(db, identity)
        row = (
            (
                await db.execute(
                    text("SELECT * FROM bill_reports WHERE id=:id AND merchant=:m AND app_id=:a"),
                    dict(id=report, m=merchant.wx.merchant_id, a=merchant.wx.app_id),
                )
            )
            .mappings()
            .first()
        )
        if not row:
            raise APIError(404, "REPORT_NOT_FOUND")
        start = (page - 1) * 100
        if stage:
            if (
                position is None
                or not start <= position < min(len(row.differences), start + 100)
                or not note
                or not note.strip()
            ):
                raise APIError(400, "INVALID_BILL_REVIEW")
            case = row.differences[position].get("caseId")
            if stage == "verify":
                prior = await db.scalar(
                    text(
                        "SELECT actor FROM bill_reviews WHERE ((report=:id AND position=:n) OR case_id=:case) AND stage='claim'"
                    ),
                    dict(id=report, n=position, case=case),
                )
                if not prior or prior == identity.user_id:
                    raise APIError(409, "SECOND_REVIEWER_REQUIRED")
            saved = await db.scalar(
                text("""INSERT INTO bill_reviews(report,position,stage,actor,note,case_id)
                VALUES(:id,:n,:s,:u,:note,:case) ON CONFLICT DO NOTHING RETURNING actor"""),
                dict(id=report, n=position, case=case, s=stage, u=identity.user_id, note=note),
            )
            if not saved:
                raise APIError(409, "ALREADY_REVIEWED")
        items = row.differences[start : start + 100]
        reviews = await db.execute(
            text("""SELECT position,stage,note,case_id FROM bill_reviews
             WHERE (report=:id AND position>=:start AND position<:end) OR case_id=ANY(CAST(:ids AS text[]))"""),
            dict(id=report, start=start, end=start + 100, ids=[i.get("caseId") for i in items]),
        )
        by_id = {i.get("caseId"): i for i in items}
        for index, key, value, case in reviews:
            item = by_id[case] if case else items[index - start]
            item[key] = value
        return dict(
            reportId=str(report),
            page=page,
            day=row.day.isoformat(),
            channelCount=row.channel_count,
            localCount=row.local_count,
            differenceCount=len(row.differences),
            items=items,
        )
