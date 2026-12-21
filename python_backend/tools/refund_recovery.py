"""Read-only inventory by default. Explicitly target one verified inbox entry to replay."""

import argparse
import asyncio
import os
import sys
import uuid
from pathlib import Path

from sqlalchemy import String, cast, select, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import make_session_factory
from app.domains.refund_audit import stale_duplicates, stranded_orders
from app.errors import APIError
from app.models import Order, PaymentInbox
from app.payments import process_payment_inbox


async def inventory(session):
    holds = list(await session.scalars(stranded_orders()))
    duplicates = list(await session.scalars(stale_duplicates()))
    failed = list(
        await session.scalars(
            select(PaymentInbox.id)
            .join(Order, PaymentInbox.payload["orderId"].astext == cast(Order.id, String))
            .where(
                Order.id.in_(stranded_orders()),
                PaymentInbox.payload["type"].astext == "paid",
                PaymentInbox.status == "failed",
                PaymentInbox.last_error == "REFUND_REVIEW_REQUIRED",
            )
        )
    )
    return {"holds": holds, "duplicates": duplicates, "paymentsForReview": failed}


async def main(event):
    factory, engine = make_session_factory(os.environ["DATABASE_URL"])
    try:
        async with factory.begin() as session:
            await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            data = await inventory(session)
        for kind, ids in data.items():
            for item in ids:
                print(kind, item)
        if event:
            if event not in data["duplicates"] + data["paymentsForReview"]:
                raise SystemExit("Not a replay candidate. Check current state.")
            try:
                print(await process_payment_inbox(event, factory))
            except APIError as error:
                if error.code != "MULTIPLE_REFUND_CONFLICT":
                    raise
                print("Review required", event)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=uuid.UUID)
    asyncio.run(main(parser.parse_args().replay))
