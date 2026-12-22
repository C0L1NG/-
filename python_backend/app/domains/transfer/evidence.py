"""Immutable dispatch reservation and mutable channel evidence must agree."""

from sqlalchemy import text

CONFLICT = """(
    (SELECT count(*) FROM operator_audit a WHERE a.operation='transfer.dispatch'
       AND a.target=j.withdrawal_id AND a.status=202) <>
       CASE WHEN j.state IN ('queued','blocked') THEN 0 ELSE 1 END
    OR CASE WHEN j.state IN ('queued','blocked') THEN j.attempts<>0 OR j.bill_no IS NOT NULL OR j.package IS NOT NULL
      WHEN j.attempts<=0 OR (j.bill_no IS NOT NULL AND btrim(j.bill_no)='') THEN true
      WHEN j.state='waiting' THEN j.bill_no IS NULL OR nullif(btrim(j.package),'') IS NULL
      WHEN j.state='unknown' THEN j.package IS NOT NULL
      ELSE j.bill_no IS NULL OR j.package IS NOT NULL END)"""


async def conflict(db, wid):
    return await db.scalar(
        text(f"SELECT {CONFLICT} FROM transfer_jobs j WHERE j.withdrawal_id=:id"), {"id": wid}
    )
