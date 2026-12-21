"""Synthetic local baseline, not a production capacity/SLA claim."""

import argparse
import asyncio
import json
import math
import sys
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.commission import process_order_commission  # noqa: E402
from app.exports import stream_audit_csv  # noqa: E402
from app.models import Order, User, Wallet  # noqa: E402
from app.payments import PaymentNotice, accept_payment_notice  # noqa: E402
from app.queries.admin_network import network_page  # noqa: E402
from app.reconciliation import reconcile  # noqa: E402
from tools.test_database import temporary_database  # noqa: E402


def p95(samples):
    return round(sorted(samples)[math.ceil(len(samples) * 0.95) - 1], 2) if samples else None


def observe(engine):
    # Local benchmark engine only. The connection timing includes pre-ping and
    # transaction setup, so it is an upper bound on pool queueing time.
    acquisition, queries, locks = [], [], []
    platform_locks = []
    tail = []

    def begin(session, transaction):
        if not transaction.nested and transaction.parent is None:
            session.info["started"] = time.perf_counter()

    def connected(session, transaction, connection):
        start = session.info.pop("started", None)
        if start is not None and connection.engine is engine:
            acquisition.append((time.perf_counter() - start) * 1000)

    def before(conn, cursor, statement, params, ctx, many):
        ctx.benchmark_start = time.perf_counter()

    def after(conn, cursor, statement, params, ctx, many):
        duration = (time.perf_counter() - ctx.benchmark_start) * 1000
        queries.append(duration)
        if "FOR UPDATE" in statement or "pg_advisory_xact_lock" in statement:
            locks.append(duration)
            if "platform_wallets" in statement:
                platform_locks.append(duration)
                conn.info.setdefault("platform_return", time.perf_counter())

    def committing(conn):
        returned = conn.info.pop("platform_return", None)
        if returned is not None:
            tail.append((time.perf_counter() - returned) * 1000)

    hooks = [
        (Session, "after_transaction_create", begin),
        (Session, "after_begin", connected),
        (engine, "commit", committing),
        (engine, "rollback", committing),
        (engine, "before_cursor_execute", before),
        (engine, "after_cursor_execute", after),
    ]
    for hook in hooks:
        event.listen(*hook)

    def finish():
        for hook in hooks:
            event.remove(*hook)
        return {
            "transactionToConnectionP95Ms": p95(acquisition),
            "statementP95Ms": p95(queries),
            "lockingStatementP95Ms": p95(locks),
            "platformLockStatementP95Ms": p95(platform_locks),
            "statementCount": len(queries),
            "platformReturnToCommitP95Ms": p95(tail),
        }

    return finish


async def synthetic_orders(factory, count, teams=1, hot=False, *, merchant=False):
    async with factory() as session:
        async with session.begin():
            roots = [User(referral_code="capacity-root-" + uuid.uuid4().hex) for _ in range(teams)]
            session.add_all(roots)
            await session.flush()
            children = [
                User(referral_code="capacity-" + uuid.uuid4().hex, parent_id=root.id)
                for _ in range(10)
                for root in roots
            ]
            session.add_all(children)
            await session.flush()
            agents = roots + children
            session.add_all(Wallet(user_id=agent.id) for agent in agents)
            orders = [
                Order(
                    order_no="CAP-" + uuid.uuid4().hex,
                    customer_id="synthetic",
                    promoter_id=(
                        children[0]
                        if hot and index % 5
                        else agents[(index // 5 if hot else index) % len(agents)]
                    ).id,
                    total_amount=Decimal("250.00"),
                    profit_amount=Decimal("100.00"),
                    payment_status="pending" if merchant else "paid",
                    paid_at=None if merchant else datetime.now(timezone.utc),
                )
                for index in range(count)
            ]
            session.add_all(orders)
            await session.flush()
            return [str(order.id) for order in orders]


async def run(count, concurrency, output, teams=1, hot=False, refund_every=0, merchant=False):
    async with temporary_database() as factory:
        ids = await synthetic_orders(factory, count, teams, hot, merchant=merchant)
        limiter = asyncio.Semaphore(concurrency)
        timings = []

        refunds = []

        async def notify(order_id, kind):
            return await accept_payment_notice(
                PaymentNotice(
                    provider="capacity",
                    eventId=uuid.uuid4().hex,
                    orderId=order_id,
                    type=kind,
                    transactionId=kind + "-" + uuid.uuid4().hex,
                    amount=Decimal("250.00"),
                ),
                factory,
            )

        async def settle(index, order_id):
            async with limiter:
                started = time.perf_counter()
                result = (
                    await notify(order_id, "paid")
                    if merchant
                    else await process_order_commission(order_id, factory)
                )
                if result["status"] != "settled":
                    raise RuntimeError(f"Unexpected settlement result: {result}")
                timings.append((time.perf_counter() - started) * 1000)

                if refund_every and index % refund_every == 0:
                    started = time.perf_counter()
                    result = await notify(order_id, "refunded")
                    if result["status"] != "refunded":
                        raise RuntimeError(f"Unexpected refund result: {result}")
                    refunds.append((time.perf_counter() - started) * 1000)

        # Sample waiters via a separate autocommit connection, without attributing
        # execution time of a locking statement to lock waits.
        samples = []
        stop = asyncio.Event()

        async def sample():
            async with factory.kw["bind"].connect() as connection:
                connection = await connection.execution_options(isolation_level="AUTOCOMMIT")
                while not stop.is_set():
                    samples.append(
                        await connection.scalar(
                            text("""
                    SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()
                    AND wait_event_type='Lock' AND query LIKE '%platform_wallets%'
                    AND pid<>pg_backend_pid()
                    """)
                        )
                    )
                    await asyncio.sleep(0.02)

        sampler = asyncio.create_task(sample())
        finish = observe(factory.kw["bind"].sync_engine)
        start = time.perf_counter()
        try:
            async with asyncio.TaskGroup() as group:
                for index, order_id in enumerate(ids, 1):
                    group.create_task(settle(index, order_id))
        finally:
            elapsed = time.perf_counter() - start
            metrics = finish()
            stop.set()
            await sampler
            metrics.update(
                platformWaiterPeak=max(samples, default=0), platformWaiterSamples=len(samples)
            )
        start = time.perf_counter()
        issues = await reconcile(factory)
        audit_ms = (time.perf_counter() - start) * 1000
        if issues:
            raise RuntimeError(issues)
        start = time.perf_counter()
        async with factory() as session:
            network = await network_page(session, None, 1, 20, None, "")
        network_ms = (time.perf_counter() - start) * 1000
        start = time.perf_counter()
        exported = sum(
            [len(chunk.encode()) async for chunk in stream_audit_csv(factory, "all", "")]
        )
        export_ms = (time.perf_counter() - start) * 1000
        result = {
            "environment": "synthetic disposable PostgreSQL, local machine; not production capacity",
            **metrics,
            "merchant": merchant,
            "hotAgent": hot,
            "refundCount": len(refunds),
            "refundP95Ms": p95(refunds),
            "orders": count,
            "concurrency": concurrency,
            "settlementSeconds": round(elapsed, 3),
            "ordersPerSecond": round(count / elapsed, 2),
            "settlementP95Ms": p95(timings),
            "reconciliationMs": round(audit_ms, 2),
            "discrepancies": len(issues),
            "networkQueryMs": round(network_ms, 2),
            "rootTeams": network["total"],
            "exportMs": round(export_ms, 2),
            "exportBytes": exported,
        }
        if output:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--orders", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument(
        "--merchant", action="store_true", help="Include durable payment receipt and processing"
    )
    parser.add_argument("--teams", type=int, default=1)
    parser.add_argument("--hot", action="store_true", help="Route 80%% of orders to one agent")
    parser.add_argument("--refund-every", type=int, default=0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.orders <= 10000 or not 1 <= args.concurrency <= 32:
        parser.error("orders: 1..10000, concurrency: 1..32")
    if not 1 <= args.teams <= 100 or args.refund_every < 0:
        parser.error("teams: 1..100, refund-every: 0 or higher")
    asyncio.run(
        run(
            args.orders,
            args.concurrency,
            args.output,
            args.teams,
            args.hot,
            args.refund_every,
            args.merchant,
        )
    )
