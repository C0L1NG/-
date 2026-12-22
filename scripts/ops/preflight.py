"""Validate resolved Compose settings without printing credentials."""

import json
import re
import uuid
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit


def check(services):
    api = services["api"]["environment"]
    if api["APP_ENV"] == "development":
        return
    if api["APP_ENV"] != "production":
        raise ValueError("Unknown APP_ENV")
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
        not runtime.username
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


if __name__ == "__main__":
    raw = subprocess.run(
        ["docker", "compose", *sys.argv[1:], "config", "--format", "json"],
        capture_output=True,
        check=True,
    ).stdout
    try:
        services = json.loads(raw)["services"]
        check(services)
        release = Path("release-images.env")
        if release.exists():
            refs = dict(line.split("=", 1) for line in release.read_text().splitlines())
            if services["api"]["environment"]["APP_ENV"] != "production":
                raise ValueError("Release requires APP_ENV=production")
            for name in ("migrate", "api", "worker", "web"):
                expected = refs["WEB_IMAGE" if name == "web" else "BACKEND_IMAGE"]
                if "@sha256:" not in expected or services[name]["image"] != expected:
                    raise ValueError("Release digest mismatch")
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print("Compose preflight passed")
