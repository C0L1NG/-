"""Validate resolved Compose settings without printing credentials."""

import json
import re
import uuid
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit


def check(services, project):
    api = services["api"]["environment"]
    if api["APP_ENV"] == "development":
        if api.get("TENANT_ID"):
            raise ValueError("Production mode required for dedicated Compose tenants")
        return
    if api["APP_ENV"] != "production":
        raise ValueError("Unknown APP_ENV")
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,47}", project) or any(
        services[s]["environment"].get("TENANT_ID") != project
        for s in ("api", "worker", "web", "migrate")
    ):
        raise ValueError("Tenant and Compose project must match on every service")
    if any(
        services[s]["environment"].get("APP_ENV") != "production"
        for s in ("worker", "migrate")
    ):
        raise ValueError("Inconsistent environment")
    if services["worker"]["environment"]["DATABASE_URL"] != api["DATABASE_URL"]:
        raise ValueError("Worker must share the tenant runtime database")
    try:
        keys = json.loads(api.get("ADMIN_MFA_JSON") or "{}")
        if (
            not isinstance(keys, dict)
            or len(keys) < 2
            or len(set(keys.values())) != len(keys)
            or any(
                str(uuid.UUID(k)) != k or not re.fullmatch("[A-Z2-7]{32}", v)
                for k, v in keys.items()
            )
        ):
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise ValueError(
            "Configure distinct MFA seeds for at least two admin UUIDs"
        ) from None
    web = services["web"]["environment"]
    api_origin = api.get("API_ORIGIN", "")
    for site in (api_origin, web["WEB_ORIGIN"]):
        if not re.fullmatch(r"https://[a-z0-9-]+(?:\.[a-z0-9-]+)+", site):
            raise ValueError("Dedicated API and Web HTTPS hostnames required")
    if (
        web["WEB_ORIGIN"] == api_origin
        or not api["AGENT_REFERRAL_BASE_URL"].startswith(web["WEB_ORIGIN"] + "/")
        or any(
            web.get(k) != "http://api:3000"
            for k in ("AGENT_API_BASE_URL", "ADMIN_API_BASE_URL")
        )
    ):
        raise ValueError("Invalid tenant routing")
    origin = urlsplit(web["WEB_ORIGIN"])
    if (
        origin.scheme != "https"
        or not origin.hostname
        or origin.username is not None
        or origin.path
        or origin.query
        or origin.fragment
    ):
        raise ValueError("WEB_ORIGIN must be an HTTPS origin")
    runtime = urlsplit(api["DATABASE_URL"])
    migration = urlsplit(services["migrate"]["environment"]["DATABASE_URL"])
    if (runtime.hostname, runtime.port or 5432, runtime.path) != (
        "database",
        5432,
        "/commission",
    ):
        raise ValueError("Built-in backup requires the Compose commission database")
    if (runtime.hostname, runtime.port or 5432, runtime.path) != (
        migration.hostname,
        migration.port or 5432,
        migration.path,
    ):
        raise ValueError("Runtime and migration storage differ")
    if (
        runtime.username != "commission_app"
        or runtime.query
        or migration.query
        or not runtime.username
        or not migration.username
        or not runtime.password
        or not migration.password
        or unquote(runtime.username) in {"postgres", unquote(migration.username)}
        or unquote(runtime.password) == unquote(migration.password)
    ):
        raise ValueError("Use independent database users and passwords")
    if services["database"].get("ports") or any(
        p.get("host_ip") != "127.0.0.1"
        for service in ("web", "api")
        for p in services[service]["ports"]
    ):
        raise ValueError("Only loopback ingress is permitted")
    if bool(api.get("WECHAT_PAY_CONFIG_FILE")) == bool(
        api.get("PAYMENT_WEBHOOK_SECRET")
    ):
        raise ValueError("Configure exactly one trusted payment ingress")
    if api["BFF_CONTEXT_SECRET"] != web["BFF_CONTEXT_SECRET"]:
        raise ValueError("BFF secret mismatch")


def check_images(services, release):
    refs = dict(line.split("=", 1) for line in release.read_text().splitlines())
    if services["api"]["environment"]["APP_ENV"] != "production":
        raise ValueError("Release requires APP_ENV=production")
    for name in ("migrate", "api", "worker", "web"):
        expected = refs["WEB_IMAGE" if name == "web" else "BACKEND_IMAGE"]
        if (
            not re.fullmatch(r"[^\s@]+@sha256:[0-9a-f]{64}", expected)
            or services[name]["image"] != expected
        ):
            raise ValueError("Release digest mismatch")


if __name__ == "__main__":
    raw = subprocess.run(
        ["docker", "compose", *sys.argv[1:], "config", "--format", "json"],
        capture_output=True,
        check=True,
    ).stdout
    try:
        spec = json.loads(raw)
        services = spec["services"]
        check(services, spec["name"])
        release = Path("release-images.env")
        if release.exists():
            check_images(services, release)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print("Compose preflight passed")
