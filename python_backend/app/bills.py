"""Read-only direct merchant statement comparison. Never post funds from a daily file."""

import csv
import io
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import select

from .db import begin_read_snapshot
from .errors import APIError
from .models import Order, Refund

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
    orders = select(Order.order_no, Order.payment_reference, Order.total_amount).where(
        Order.paid_at >= start,
        Order.paid_at < end,
        Order.payment_reference.startswith("wechatpay:"),
    )
    refunds = (
        select(Order.order_no, Refund.payment_reference, Refund.total_amount)
        .join(Refund, Refund.order_id == Order.id)
        .where(
            Refund.created_at >= start,
            Refund.created_at < end,
            Refund.payment_reference.startswith("wechatpay:"),
        )
    )
    async with factory() as db:
        await begin_read_snapshot(db)
        local = {(False, n, r): v for n, r, v in await db.execute(orders)}
        local.update({(True, n, r): v for n, r, v in await db.execute(refunds)})
    differences = []
    for k in sorted(remote.keys() | local.keys()):
        if k not in remote:
            reason = "LOCAL_ONLY"
        elif not remote[k][1]:
            reason = "REFUND_REVIEW"
        elif k not in local:
            reason = "CHANNEL_ONLY"
        elif remote[k][0] != local[k]:
            reason = "AMOUNT"
        else:
            continue
        differences.append(dict(orderNo=k[1], refund=k[0], reason=reason))
    return dict(
        day=day.isoformat(),
        channelCount=len(remote),
        localCount=len(local),
        differenceCount=len(differences),
        items=differences[:100],
    )
