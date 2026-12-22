"""Signed HTTP settlement against check-stack's disposable database only."""

import hashlib
import hmac
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.request import ProxyHandler, Request, build_opener

from recovery import run

project = os.environ["COMPOSE_PROJECT_NAME"]
if not re.fullmatch(r"folio-ci-[0-9a-f]{16}", project):
    raise SystemExit("Requires disposable project")
dc = ["docker", "compose", "-p", project]
base = run(*dc, "port", "api", "3000")
if not re.fullmatch(r"127\.0\.0\.1:[0-9]+", base):
    raise SystemExit("Requires loopback")


def sql(query):
    return run(
        *dc,
        "exec",
        "-T",
        "database",
        "psql",
        "-XAtq",
        "-v",
        "ON_ERROR_STOP=1",
        "-U",
        "postgres",
        "-d",
        "commission",
        "-c",
        query,
    )


ids = sql("""
SET ROLE commission_app;
INSERT INTO users(referral_code) VALUES ('ci-parent');
INSERT INTO users(referral_code,parent_id) SELECT 'ci-seller',id FROM users WHERE referral_code='ci-parent';
INSERT INTO wallets(user_id) SELECT id FROM users WHERE referral_code IN ('ci-parent','ci-seller');
INSERT INTO orders(order_no,customer_id,promoter_id,total_amount,profit_amount)
 SELECT 'ci-'||n,'synthetic',id,250,100 FROM users,generate_series(1,12) n
 WHERE referral_code='ci-seller' RETURNING id;
""").splitlines()
if len(ids) != 12:
    raise RuntimeError("Synthetic order count mismatch")


def notify(pair):
    order_id, kind = pair
    event = kind + order_id
    raw = json.dumps(
        dict(
            provider="exercise",
            orderId=order_id,
            type=kind,
            eventId=event,
            transactionId=event,
            amount="250.00",
        )
    ).encode()
    ts = str(int(time.time()))
    signature = hmac.new(
        os.environ["PAYMENT_WEBHOOK_SECRET"].encode(),
        ts.encode() + b"." + raw,
        hashlib.sha256,
    ).hexdigest()
    request = Request(
        f"http://{base}/api/payments/webhook",
        data=raw,
        headers={
            "Host": os.environ["API_ORIGIN"].split("//")[1],
            "Content-Type": "application/json",
            "X-Payment-Timestamp": ts,
            "X-Payment-Signature": signature,
        },
    )
    with build_opener(ProxyHandler({})).open(request, timeout=15) as response:
        if json.load(response)["status"] not in {
            "settled",
            "refunded",
            "already_processed",
        }:
            raise RuntimeError("Unexpected payment result")


with ThreadPoolExecutor(max_workers=6) as pool:
    for kind, orders in (("paid", ids), ("refunded", ids[:3])):
        list(pool.map(notify, [(key, kind) for key in orders for _ in range(2)]))
balances = sql("""
SELECT (SELECT balance FROM platform_wallets WHERE id='platform')=270
 AND (SELECT balance FROM wallets w JOIN users u ON u.id=w.user_id WHERE referral_code='ci-parent')=189
 AND (SELECT balance FROM wallets w JOIN users u ON u.id=w.user_id WHERE referral_code='ci-seller')=441
 AND (SELECT count(*) FROM payment_events)=15;
""")
if balances != "t":
    raise RuntimeError("Unexpected final balances")
print(
    "Verified 12 signed payments, 3 refunds, duplicate delivery and 30/49/21 balances"
)
