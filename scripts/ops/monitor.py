"""Report aggregate signals only. Never forward raw SQL output, URLs or container logs."""

import json
import os
import shutil
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from recovery import run

QUERY = """
SELECT json_build_object(
 'database_tenant',(SELECT tenant_id FROM tenant_binding WHERE singleton),
 'channel_reviews',(SELECT count(*) FROM checkout_intents WHERE channel_state='REVIEW' OR (channel_state='PENDING' AND next_check<now()-interval '5 minutes')),
 'transfer_identity_mismatch',(SELECT count(*) FROM transfer_jobs WHERE block_reason IN ('MERCHANT_MISMATCH','EVIDENCE_CONFLICT')),
 'transfers_stuck',(SELECT count(*) FROM transfer_jobs WHERE (state='blocked' AND coalesce(block_reason,'') NOT IN ('GATE_CLOSED','REAPPROVAL_REQUIRED')) OR (state='unknown' AND attempts>=3) OR (state NOT IN ('success','failed') AND next_check<now()-interval '5 minutes')),
 'risk_blocks',(SELECT count(*) FROM operator_audit WHERE created_at>now()-interval '5 minutes' AND code LIKE 'RISK_%'),
 'overdue_receipts', (SELECT count(*) FROM payment_inbox WHERE status <> 'processed' AND created_at < now()-interval '5 minutes'),
 'exhausted_receipts', (SELECT count(*) FROM payment_inbox WHERE status <> 'processed' AND attempts>=20),
 'refund_holds', (SELECT count(*) FROM orders WHERE refund_pending AND updated_at < now()-interval '5 minutes'),
 'payment_mismatch', (SELECT count(*) FROM payment_inbox WHERE status='failed' AND last_error IN ('REFUND_PAYMENT_MISMATCH','PAYMENT_AMOUNT_MISMATCH')),
 'open_cases', (SELECT count(*) FROM reconciliation_cases WHERE status <> 'resolved'),
 'processing_stalled', (SELECT count(*) FROM withdrawals WHERE status='processing' AND NOT EXISTS(SELECT FROM transfer_jobs j WHERE j.withdrawal_id=withdrawals.id AND j.state='blocked' AND j.block_reason IN ('GATE_CLOSED','REAPPROVAL_REQUIRED')) AND updated_at<now()-interval '30 minutes'),
 'unsettled_orders', (SELECT count(*) FROM orders WHERE payment_status='paid' AND settlement_status='pending' AND paid_at<now()-interval '5 minutes'),
 'worker_failures', (SELECT 2-count(*) FROM worker_health WHERE last_error IS NULL AND
 ((name='payment-recovery' AND last_success_at > now()-interval '90 seconds') OR
 (name='financial-audit' AND last_success_at > now()-interval '900 seconds'))),
 'lock_waits', (SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock' AND query_start<now()-interval '3 seconds'),
 'connections_pct',(SELECT 100*count(*) / current_setting('max_connections')::int FROM pg_stat_activity WHERE backend_type='client backend')
)
"""


def collect(dc, state):
    metrics = {}
    for name in ("api", "web", "worker", "database"):
        try:
            ids = run(*dc, "ps", "-q", name, timeout=8).splitlines()
            statuses = run(
                "docker", "inspect", "-f", "{{.State.Health.Status}}", *ids, timeout=5
            ).splitlines()
            metrics[name + "_unhealthy"] = int(
                not statuses or any(s != "healthy" for s in statuses)
            )
        except Exception:
            metrics[name + "_unhealthy"] = 1
    try:
        result = run(
            *dc,
            "exec",
            "-T",
            "-e",
            "PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=5000",
            "database",
            "psql",
            "-XAt",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "postgres",
            "-d",
            "commission",
            "-c",
            QUERY,
            timeout=10,
        )
        db = json.loads(result)
        metrics["tenant_mismatch"] = int(db.pop("database_tenant", None) != state.name)
        metrics.update(db)
    except Exception:
        metrics["database_probe_failed"] = 1
    try:
        log = run(
            *dc,
            "logs",
            "--no-color",
            "--since",
            "5m",
            "--tail",
            "20000",
            "api",
            timeout=12,
        )
        metrics["audit_errors"] = log.count("operator_audit_failed request_id=")
        metrics["api_5xx"] = log.count("folio_http_5xx request_id=")
        metrics["notice_errors"] = log.count("folio_notice_failure request_id=")
    except Exception:
        metrics["log_probe_failed"] = 1
    try:
        metrics.update(host_metrics())
    except (OSError, KeyError, ValueError):
        metrics["host_probe_failed"] = 1
    for key, limit in (("backup", 26 * 3600), ("restore-check", 8 * 86400)):
        path = state / key
        metrics[key + "_stale"] = int(
            not path.exists() or not 0 <= time.time() - path.stat().st_mtime <= limit
        )
        if path.exists():
            try:
                evidence = json.loads(path.read_text())
                if (
                    evidence.get("tenant") != state.name
                    or evidence.get("action") != key
                ):
                    metrics[key + "_stale"] = 1
            except (ValueError, OSError, AttributeError):
                metrics[key + "_stale"] = 1
        metrics[key + "_failed"] = int((state / (key + ".failed")).exists())
    return metrics


def host_metrics():
    metrics = {}
    space = shutil.disk_usage(os.getenv("FOLIO_DISK_PATH", "/"))
    metrics["disk_pct"] = 100 - space.free * 100 // space.total
    metrics["load_pct"] = int(os.getloadavg()[1] * 100 / (os.cpu_count() or 1))
    if Path("/proc/meminfo").exists():
        memory = {
            k: int(v.split()[0])
            for k, v in (
                line.split(":")
                for line in Path("/proc/meminfo").read_text().splitlines()
            )
        }
        metrics["memory_pct"] = 100 - memory["MemAvailable"] * 100 // memory["MemTotal"]
    return metrics


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def deliver(url, payload):
    target = urlsplit(url)
    if (
        target.scheme != "https"
        or not target.hostname
        or target.username
        or target.fragment
    ):
        raise ValueError("Invalid HTTPS webhook endpoint")
    request = Request(
        url, json.dumps(payload).encode(), {"Content-Type": "application/json"}
    )
    with build_opener(ProxyHandler({}), NoRedirects()).open(
        request, timeout=6
    ) as response:
        if not 200 <= response.status < 300:
            raise RuntimeError("Notification rejected")


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data))
    os.replace(temp, path)


def active_alerts(metrics):
    limits = {"disk_pct": 85, "memory_pct": 90, "load_pct": 150, "connections_pct": 85}
    return sorted(k for k, v in metrics.items() if v >= limits.get(k, 1))


def report(metrics, state, host):
    active = active_alerts(metrics)
    path = state / "alerts.json"
    previous = (
        json.loads(path.read_text()) if path.exists() else {"active": [], "sent": 0}
    )
    now = int(time.time())
    status = "alert" if active else ("recovered" if previous["active"] else "ok")
    payload = {
        "service": host,
        "status": status,
        "active": active,
        "metrics": metrics,
        "time": now,
    }
    print(json.dumps(payload, sort_keys=True), flush=True)
    if active != previous["active"] or (active and now - previous["sent"] >= 1800):
        if url := os.getenv("ALERT_WEBHOOK_URL"):
            deliver(url, payload)
        save(path, {"active": active, "sent": now})
    return bool(active)
