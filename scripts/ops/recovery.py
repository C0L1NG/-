"""Stream PostgreSQL archives to a dedicated encrypted repository; never restore in place."""

import json
import os
import re
import secrets
import subprocess
import time
from pathlib import Path

RESTIC = "restic/restic:0.18.1@sha256:39d9072fb5651c80d75c7a811612eb60b4c06b32ffe87c2e9f3c7222e1797e76"


def run(*args, timeout=600):
    return (
        subprocess.run(args, capture_output=True, check=True, timeout=timeout)
        .stdout.decode()
        .strip()
    )


def stream(source, destination):
    # Check both exit codes: a clean EOF from a failed pg_dump is NOT a usable backup.
    with subprocess.Popen(
        source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as producer:
        try:
            result = subprocess.run(
                destination,
                stdin=producer.stdout,
                capture_output=True,
                check=True,
                timeout=3600,
            )
            if producer.wait(timeout=30):
                raise RuntimeError("stream producer failed")
            return result.stdout.decode()
        finally:
            if producer.poll() is None:
                producer.kill()


def repo():
    env = Path(os.environ["RESTIC_ENV_FILE"]).resolve(strict=True)
    if env.stat().st_mode & 0o077:
        raise PermissionError("restic credentials require mode 600")
    command = ["docker", "run", "--rm", "-i", "--env-file", str(env)]
    # Optional local volume for the disposable CI exercise only.
    volume = os.getenv("FOLIO_TEST_VOLUME")
    if volume:
        if not re.fullmatch(r"folio-ci-[0-9a-f]{16}-backup", volume):
            raise ValueError("Invalid test volume")
        command += ["--network", "none", "--volume", f"{volume}:/repo"]
    return [*command, RESTIC, "--no-cache"]


def latest(host):
    snapshots = json.loads(
        run(
            *repo(),
            "snapshots",
            "--json",
            "--host",
            host,
            "--tag",
            "complete",
            "--latest",
            "1",
        )
    )
    if len(snapshots) != 1 or not re.fullmatch("[0-9a-f]{64}", snapshots[0]["id"]):
        raise RuntimeError("Missing complete snapshot")
    return snapshots[0]["id"]


def backup(dc, host):
    source = [
        *dc,
        "exec",
        "-T",
        "database",
        "pg_dump",
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--lock-wait-timeout=10s",
        "-U",
        "postgres",
        "commission",
    ]
    output = stream(
        source,
        [
            *repo(),
            "backup",
            "--json",
            "--stdin",
            "--stdin-filename",
            "commission.dump",
            "--host",
            host,
            "--tag",
            "staging",
        ],
    )
    summary = json.loads(output.splitlines()[-1])
    snapshot = summary["snapshot_id"]
    if (
        not re.fullmatch("[0-9a-f]{64}", snapshot)
        or summary["total_bytes_processed"] <= 0
    ):
        raise RuntimeError("Incomplete snapshot")
    run(*repo(), "tag", "--set", "complete", snapshot)
    return latest(host)


def restore_check(dc, host):
    snapshot = latest(host)
    images = []
    for service in ("database", "api"):
        container = run(*dc, "ps", "-q", service)
        images.append(run("docker", "inspect", "-f", "{{.Image}}", container))
    db_image, api_image = images
    name = "folio-verify-" + secrets.token_hex(8)
    password = secrets.token_hex(32)
    run("docker", "network", "create", "--internal", name)
    try:
        run(
            "docker",
            "run",
            "--rm",
            "-d",
            "--network",
            name,
            "--name",
            name,
            "-e",
            "POSTGRES_DB=verify",
            "-e",
            f"POSTGRES_PASSWORD={password}",
            db_image,
        )
        try:
            for _ in range(60):
                try:
                    run(
                        "docker",
                        "exec",
                        name,
                        "pg_isready",
                        "-h",
                        "127.0.0.1",
                        "-U",
                        "postgres",
                        "-d",
                        "verify",
                        timeout=6,
                    )
                    break
                except subprocess.CalledProcessError:
                    time.sleep(1)
            else:
                raise TimeoutError("restore database")
            stream(
                [*repo(), "dump", snapshot, "/commission.dump"],
                [
                    "docker",
                    "exec",
                    "-i",
                    name,
                    "pg_restore",
                    "--exit-on-error",
                    "--no-owner",
                    "--no-privileges",
                    "-U",
                    "postgres",
                    "-d",
                    "verify",
                ],
            )
            isolated = [
                "docker",
                "run",
                "--rm",
                "--network",
                name,
                "-e",
                f"TENANT_ID={host}",
                "-e",
                f"DATABASE_URL=postgresql://postgres:{password}@{name}:5432/verify",
                api_image,
                "python",
            ]
            run(*isolated, "tools/migrate.py", "check")
            run(*isolated, "-m", "app.verify_restore")
        finally:
            run("docker", "rm", "-f", name)
    finally:
        run("docker", "network", "rm", name)
    return snapshot
