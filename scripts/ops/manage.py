"""Run a single host-side operation from the root of an installed release."""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

from monitor import collect, report, save
from preflight import check
from recovery import backup, repo, restore_check, run


def repository_guard(host, state, action):
    import hashlib

    from fleet import fields, private

    root = Path(os.environ["FOLIO_TENANT_ROOT"])
    folder = root / host
    path = Path(os.environ["RESTIC_ENV_FILE"])
    if (
        not root.is_absolute()
        or folder.is_symlink()
        or path != folder / "restic.env"
        or path.stat().st_uid != os.geteuid()
    ):
        raise ValueError("foreign_repository")
    env = fields(private(path))
    dest = env["RESTIC_REPOSITORY"]
    if not dest or not env.get("RESTIC_PASSWORD"):
        raise ValueError("missing_repository")
    digest = hashlib.sha256(dest.encode()).hexdigest()
    pin = state / "repository.json"
    if action == "init" and not pin.exists():
        run(*repo(), "init")
    config = json.loads(run(*repo(), "cat", "config"))
    identity = config["id"]
    if not re.fullmatch("[a-f0-9]{64}", identity):
        raise ValueError("repository_identity")
    record = dict(tenant=host, repository=identity, target=digest)
    if action in ("init", "enroll"):
        import fcntl

        with (state.parent / ".enrollment").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if (
                action == "enroll"
                and os.getenv("CONFIRM_REPOSITORY") != host + "/" + identity
            ):
                raise ValueError("confirm_repository")
            for other in state.parent.glob("*/repository.json"):
                if (
                    other != pin
                    and json.loads(other.read_text())["repository"] == identity
                ):
                    raise ValueError("shared_repository")
            if not pin.exists():
                save(pin, record)
                pin.chmod(0o600)
    if json.loads(private(pin).read_text()) != record:
        raise ValueError("repository_drift")


def main(action):
    os.umask(0o077)
    host = os.environ["COMPOSE_PROJECT_NAME"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]+", host):
        raise ValueError("Explicit project name required")
    dc = ["docker", "compose", "-p", host]
    from launch import revoke

    if action in ("pause", "readiness"):
        epoch = revoke(dc, host)
        if action == "pause":
            return 0
    state = Path(os.environ["FOLIO_STATE_DIR"]) / host
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    if action == "readiness":
        (state / "readiness").unlink(missing_ok=True)
    try:
        services = json.loads(run(*dc, "config", "--format", "json"))["services"]
        if services["api"]["environment"]["APP_ENV"] != "production":
            raise ValueError("Operational commands require production settings")
        check(services, host)
    except Exception:
        if action in ("monitor", "backup", "restore-check"):
            revoke(dc, host)
        raise
    if action not in ("monitor", "backup", "restore-check"):
        repository_guard(host, state, action)
    if action == "readiness":
        from launch import gate

        gate(host, dc, services, state, epoch)
        return 0
    if action in ("init", "enroll"):
        return 0
    if action == "monitor":
        from launch import gate_sql, running

        metrics = collect(dc, state)
        if metrics.get("database_probe_failed") and not metrics.get("tenant_mismatch"):
            try:
                revoke(dc, host)
            except Exception:
                metrics["gate_unreachable"] = 1
        if metrics.get("database_probe_failed") or metrics.get("tenant_mismatch"):
            return int(report(metrics, state, host))
        try:
            running(dc, services)
            from monitor import active_alerts

            if active_alerts(metrics):
                revoke(dc, host)
            elif epoch := gate_sql(
                dc,
                "SELECT epoch FROM payout_gate WHERE singleton AND revision IS NOT NULL",
            ):
                if not re.fullmatch("[a-f0-9-]{36}", epoch):
                    raise ValueError("invalid_boot")
                repository_guard(host, state, action)
                if (
                    gate_sql(
                        dc,
                        f"""UPDATE payout_gate SET heartbeat=clock_timestamp()
                    WHERE epoch='{epoch}' AND revision IS NOT NULL AND heartbeat > clock_timestamp()-interval '5 minutes'
                    AND (SELECT tenant_id FROM tenant_binding WHERE singleton)='{host}' RETURNING epoch""",
                    )
                    != epoch
                ):
                    raise ValueError("lease_expired")
        except Exception:
            metrics["runtime_drift"] = 1
            try:
                revoke(dc, host)
            except Exception:
                metrics["gate_unreachable"] = 1
        return int(report(metrics, state, host))
    ok = state / action
    failed = state / (action + ".failed")
    started = time.monotonic()
    try:
        repository_guard(host, state, action)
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
        revoke(dc, host)
        raise
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "pause",
            "init",
            "enroll",
            "backup",
            "restore-check",
            "monitor",
            "readiness",
        ],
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
