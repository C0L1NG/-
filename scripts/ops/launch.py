"""Release-only, non-mutating checks. Never dump Compose metadata or HTTP bodies."""

import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from fleet import inventory
from monitor import NoRedirects, active_alerts, collect, save
from preflight import check_images
from recovery import latest, run


def public_checks(tenant, web, api):
    client = build_opener(ProxyHandler({}), NoRedirects())
    for origin, path, status in [
        (web, "/login", 200),
        (web, "/api/admin/overview", 401),
        (web, "/api/agent/overview", 401),
        (api, "/api/agent/overview", 401),
        (api, "/api/admin/overview", 401),
        (api, "/docs", 404),
        (api, "/openapi.json", 404),
        (api, "/health/ready", 404),
        (web, "/health/live", 404),
    ]:
        try:
            handle = client.open(Request(origin + path), timeout=8)
        except HTTPError as exc:
            handle = exc
        with handle as response:
            if status == 404 and response.status in (403, 404):
                continue
            if response.status != status or response.headers.get_all(
                "X-Folio-Tenant"
            ) != [tenant]:
                raise ValueError("public_route_or_tenant")
            if status == 401 and (
                response.headers.get_content_type() != "application/json"
                or "no-store" not in response.headers.get("Cache-Control", "").lower()
            ):
                raise ValueError("private_response_cache")
            if status == 200 and response.headers.get_content_type() != "text/html":
                raise ValueError("login_page")


def gate_sql(dc, sql):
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
        sql,
    )


def runtime_check(container, env):
    raw = b""
    if env.get("WECHAT_PAY_CONFIG_FILE"):
        cfg = (
            Path(os.environ["FOLIO_TENANT_ROOT"]) / env["TENANT_ID"] / "wechat-pay.json"
        )
        from fleet import private

        raw = private(cfg).read_bytes()
        mounts = [
            m
            for m in container["Mounts"]
            if m["Destination"] == "/run/secrets/wechat_pay"
        ]
        if (
            len(mounts) != 1
            or mounts[0]["RW"]
            or Path(mounts[0]["Source"]).resolve() != cfg.resolve()
        ):
            raise ValueError("merchant_mount")
    live = json.loads(
        run("docker", "exec", container["Id"], "cat", "/tmp/folio-runtime.json")
    )
    if live != dict(
        tenant=env["TENANT_ID"],
        fingerprint=hashlib.sha256(raw).hexdigest(),
        automatic=bool(raw and json.loads(raw).get("transfer")),
    ):
        raise ValueError("merchant_drift")


def running(dc, services):
    for service in ("api", "worker", "web", "database"):
        ids = run(*dc, "ps", "-q", service).splitlines()
        if not ids:
            raise ValueError("container_missing")
        expected = services[service]
        image = run("docker", "image", "inspect", "-f", "{{.Id}}", expected["image"])
        for container in json.loads(run("docker", "inspect", *ids)):
            if service == "api":
                runtime_check(container, expected["environment"])
            actual = dict(item.split("=", 1) for item in container["Config"]["Env"])
            if container["Image"] != image or any(
                actual.get(k) != v for k, v in expected["environment"].items()
            ):
                raise ValueError("runtime_drift_" + service)


def recovery_evidence(tenant, state, snapshot):
    for name, seconds in (("backup", 26 * 3600), ("restore-check", 8 * 86400)):
        path = state / name
        data = json.loads(path.read_text())
        if (
            not 0 <= time.time() - path.stat().st_mtime <= seconds
            or (state / (name + ".failed")).exists()
            or data.get("action") != name
            or data.get("tenant") != tenant
            or data.get("snapshot") != snapshot
        ):
            raise ValueError("latest_backup_requires_restore_check")


def revoke(dc, tenant):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]+", tenant):
        raise ValueError("invalid_tenant")
    epoch = gate_sql(
        dc,
        f"""UPDATE payout_gate SET epoch=gen_random_uuid(),revision=NULL,
        snapshot=NULL,prepared_at=NULL,heartbeat=NULL,first_admin=NULL,second_admin=NULL,
        first_version=NULL,second_version=NULL
        WHERE (SELECT tenant_id FROM tenant_binding WHERE singleton)='{tenant}' RETURNING epoch""",
    )
    if not re.fullmatch("[a-f0-9-]{36}", epoch):
        raise ValueError("foreign_database")
    return epoch


def gate(tenant, dc, services, state, epoch):
    root = Path(os.environ["FOLIO_TENANT_ROOT"])
    check_images(services, Path("release-images.env"))
    revision = Path("REVISION").read_text().strip()
    if not re.fullmatch("[a-f0-9]{40}", revision):
        raise ValueError("invalid_release")
    registered, _, _ = inventory(root)[tenant]
    for name in ("database", "api", "worker", "web", "migrate"):
        for field in ("environment", "ports", "secrets"):
            if registered[name].get(field) != services[name].get(field):
                raise ValueError("registry_configuration_drift")
    api = services["api"]["environment"]["API_ORIGIN"]
    web = services["web"]["environment"]["WEB_ORIGIN"]
    alert = urlsplit(os.getenv("ALERT_WEBHOOK_URL", ""))
    if (
        alert.scheme != "https"
        or not alert.hostname
        or alert.username
        or alert.fragment
        or os.environ.get("FOLIO_TEST_VOLUME")
        or Path(os.environ["RESTIC_ENV_FILE"]).resolve()
        != (root / tenant / "restic.env").resolve()
    ):
        raise ValueError("production_alert_or_backup_settings")
    running(dc, services)
    run(
        *dc,
        "run",
        "--no-deps",
        "--rm",
        "-T",
        "migrate",
        "python",
        "tools/migrate.py",
        "check",
    )
    run(*dc, "exec", "-T", "api", "python", "-m", "app.launch")
    active = collect(dc, state)
    if active_alerts(active):
        raise ValueError("monitor_alerts")
    snapshot = latest(tenant)
    recovery_evidence(tenant, state, snapshot)
    public_checks(tenant, web, api)
    result = dict(
        tenant=tenant, revision=revision, verifiedAt=int(time.time()), snapshot=snapshot
    )
    running(dc, services)
    if (
        gate_sql(
            dc,
            f"UPDATE payout_gate SET revision='{revision}',snapshot='{snapshot}',prepared_at=now(),heartbeat=now() WHERE epoch='{epoch}' RETURNING epoch",
        )
        != epoch
    ):
        raise ValueError("boot_changed")
    result["epoch"] = epoch
    save(state / "readiness", result)
    print(json.dumps(result))
