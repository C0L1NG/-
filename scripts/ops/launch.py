"""Release-only, non-mutating checks. Never dump Compose metadata or HTTP bodies."""

import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from urllib.parse import urlsplit

from fleet import inventory
from monitor import NoRedirects, collect, save, active_alerts
from preflight import check_images
from recovery import run, latest


def public_checks(tenant, web, api):
    client = build_opener(ProxyHandler({}), NoRedirects())
    for origin, path, status in [
        (web, "/login", 200),
        (web, "/api/admin/overview", 401),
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


def running(dc, services):
    for service in ("api", "worker", "web", "database"):
        ids = run(*dc, "ps", "-q", service).splitlines()
        if not ids:
            raise ValueError("container_missing")
        expected = services[service]
        image = run("docker", "image", "inspect", "-f", "{{.Id}}", expected["image"])
        for container in json.loads(run("docker", "inspect", *ids)):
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


def gate(tenant, dc, services, state):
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
    save(state / "readiness", result)
    print(json.dumps(result))
