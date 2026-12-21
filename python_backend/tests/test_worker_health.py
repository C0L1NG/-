import os
import time

from app.worker_health import MAX_AGE, clear_heartbeats, ready, record_heartbeat


def test_worker_requires_own_fresh_success_for_both_tasks(monkeypatch, tmp_path):
    monkeypatch.setenv("WORKER_HEALTH_DIR", str(tmp_path))
    clear_heartbeats()
    assert not ready()
    record_heartbeat("payment-recovery", True)
    assert not ready()
    record_heartbeat("financial-audit", True)
    assert ready()
    record_heartbeat("payment-recovery", False)
    assert not ready()
    record_heartbeat("payment-recovery", True)
    for task, limit in MAX_AGE.items():
        expired = time.time() - limit - 1
        os.utime(tmp_path / task, (expired, expired))
        assert not ready()
        record_heartbeat(task, True)
        assert ready()
    clear_heartbeats()
    assert not ready()
