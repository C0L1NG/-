"""Run a single host-side operation from the root of an installed release."""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

from preflight import check
from monitor import collect, report, save
from recovery import backup, repo, restore_check, run


def main(action):
    os.umask(0o077)
    host = os.environ["COMPOSE_PROJECT_NAME"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]+", host):
        raise ValueError("Explicit project name required")
    state = Path(os.environ["FOLIO_STATE_DIR"]) / host
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    if action == "readiness":
        (state / "readiness").unlink(missing_ok=True)
    dc = ["docker", "compose", "-p", host]
    services = json.loads(run(*dc, "config", "--format", "json"))["services"]
    if services["api"]["environment"]["APP_ENV"] != "production":
        raise ValueError("Operational commands require production settings")
    check(services, host)
    if action == "readiness":
        from launch import gate

        gate(host, dc, services, state)
        return 0
    if action == "init":
        run(*repo(), "init")
        return 0
    if action == "monitor":
        return int(report(collect(dc, state), state, host))
    ok = state / action
    failed = state / (action + ".failed")
    started = time.monotonic()
    try:
        marker = run(
            *dc,
            "exec",
            "-T",
            "database",
            "psql",
            "-XAt",
            "-U",
            "postgres",
            "-d",
            "commission",
            "-c",
            "SELECT tenant_id FROM tenant_binding WHERE singleton",
        )
        if marker != host:
            raise ValueError("Wrong tenant database")
        snapshot = {"backup": backup, "restore-check": restore_check}[action](dc, host)
        result = {
            "tenant": host,
            "snapshot": snapshot,
            "action": action,
            "seconds": round(time.monotonic() - started, 2),
        }
        save(ok, result)
        failed.unlink(missing_ok=True)
        print(json.dumps(result))
    except Exception:
        failed.touch()
        raise
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=["init", "backup", "restore-check", "monitor", "readiness"]
    )
    action = parser.parse_args().action
    try:
        sys.exit(main(action))
    except Exception as exc:
        reason = (
            str(exc)
            if type(exc) is ValueError and re.fullmatch(r"[a-z_]+", str(exc))
            else type(exc).__name__
        )
        print(f"{action} failed: {reason}", file=sys.stderr)
        sys.exit(2)
