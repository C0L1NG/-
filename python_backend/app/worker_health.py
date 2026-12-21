"""Per-container proof of successful cycles, independent of other worker replicas."""

import os
import time
from pathlib import Path

MAX_AGE = {"payment-recovery": 90, "financial-audit": 900}


def clear_heartbeats():
    if root := os.getenv("WORKER_HEALTH_DIR"):
        directory = Path(root)
        directory.mkdir(mode=0o700, exist_ok=True)
        for name in MAX_AGE:
            (directory / name).unlink(missing_ok=True)


def record_heartbeat(name, success):
    if root := os.getenv("WORKER_HEALTH_DIR"):
        marker = Path(root) / name
        if success:
            marker.touch()
        else:
            marker.unlink(missing_ok=True)


def ready():
    root = Path(os.environ["WORKER_HEALTH_DIR"])
    try:
        return all(
            time.time() - (root / name).stat().st_mtime <= limit for name, limit in MAX_AGE.items()
        )
    except OSError:
        return False


if __name__ == "__main__":
    raise SystemExit(0 if ready() else 1)
