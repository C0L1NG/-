"""Read-only post-restore checks, with no account identifiers in the report."""

import asyncio
import os

from sqlalchemy import text

from .db import make_session_factory
from .reconciliation import reconcile


async def verify():
    factory, engine = make_session_factory(os.environ["DATABASE_URL"])
    try:
        async with factory() as session:
            if (
                await session.scalar(
                    text("SELECT count(*) FROM platform_wallets WHERE id='platform'")
                )
                != 1
            ):
                raise RuntimeError("missing platform wallet")
        differences = await reconcile(factory)
        if differences:
            raise RuntimeError(f"Reconciliation differences: {len(differences)}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(verify())
