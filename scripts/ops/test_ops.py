import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import monitor
import preflight
import recovery


class OperationsTest(unittest.TestCase):
    def test_readiness_revokes_before_config(self):
        import manage

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, COMPOSE_PROJECT_NAME="tenant", FOLIO_STATE_DIR=tmp),
            patch("launch.gate_sql", return_value="a" * 36) as sql,
            patch("manage.run", side_effect=ValueError("config")),
        ):
            with self.assertRaisesRegex(ValueError, "config"):
                manage.main("readiness")
            self.assertIn("epoch=gen_random_uuid()", sql.call_args.args[1])
            self.assertIn("tenant_binding", sql.call_args.args[1])
            self.assertEqual(manage.main("pause"), 0)
            self.assertEqual(sql.call_count, 2)

    def test_failed_backup_revokes(self):
        import manage

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, COMPOSE_PROJECT_NAME="tenant", FOLIO_STATE_DIR=tmp),
            patch("launch.revoke") as revoke,
            patch("launch.running"),
            patch("manage.report", return_value=True),
            patch("manage.collect", return_value={"backup_failed": 1}),
            patch("manage.check"),
            patch(
                "manage.run",
                return_value='{"services":{"api":{"environment":{"APP_ENV":"production"}}}}',
            ),
        ):
            self.assertEqual(manage.main("monitor"), 1)
            revoke.assert_called_once()

    def test_monitor_redelivery_dedupe_and_recovery(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, ALERT_WEBHOOK_URL="https://example.invalid/hook"),
            patch("monitor.deliver") as send,
        ):
            path = Path(tmp)
            alert = {"open_cases": 1}
            send.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                monitor.report(alert, path, "ci")
            self.assertFalse((path / "alerts.json").exists())
            send.side_effect = None
            self.assertTrue(monitor.report(alert, path, "ci"))
            self.assertTrue(monitor.report(alert, path, "ci"))
            self.assertEqual(send.call_count, 2)
            with patch("monitor.time.time", return_value=monitor.time.time() + 1900):
                self.assertTrue(monitor.report(alert, path, "ci"))
            self.assertEqual(send.call_count, 3)
            self.assertFalse(monitor.report({"open_cases": 0}, path, "ci"))
            self.assertEqual(send.call_args.args[1]["status"], "recovered")

    def test_monitor_requires_tls_and_rejects_redirects(self):
        with self.assertRaises(ValueError):
            monitor.deliver("http://example.invalid/", {})
        self.assertIsNone(monitor.NoRedirects().redirect_request(None))

    def test_missing_containers_and_backups_alert(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("monitor.run", side_effect=TimeoutError),
        ):
            metrics = monitor.collect([], Path(tmp))
            for key in (
                "web_unhealthy",
                "api_unhealthy",
                "worker_unhealthy",
                "database_probe_failed",
                "backup_stale",
                "restore-check_stale",
            ):
                self.assertEqual(metrics[key], 1)

    def test_producer_failure_must_not_promote_partial_backup(self):
        with self.assertRaises(RuntimeError):
            recovery.stream(
                [sys.executable, "-c", "print('incomplete'); exit(1)"],
                [sys.executable, "-c", "import sys; sys.stdin.read()"],
            )
        with (
            patch("recovery.repo", return_value=[]),
            patch("recovery.stream", side_effect=TimeoutError),
            patch("recovery.run") as run,
        ):
            with self.assertRaises(TimeoutError):
                recovery.backup([], "ci")
            run.assert_not_called()

    def test_production_gate(self):
        api = dict(
            APP_ENV="production",
            TENANT_ID="apple",
            API_ORIGIN="https://api.example.invalid",
            AGENT_REFERRAL_BASE_URL="https://example.invalid/register",
            ADMIN_MFA_JSON='{"00000000-0000-4000-8000-000000000001":"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","00000000-0000-4000-8000-000000000002":"BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"}',
            DATABASE_URL="postgresql://commission_app:password@database/commission",
            PAYMENT_WEBHOOK_SECRET="key",
            BFF_CONTEXT_SECRET="shared",
        )
        web = dict(
            TENANT_ID="apple",
            AGENT_API_BASE_URL="http://api:3000",
            ADMIN_API_BASE_URL="http://api:3000",
            WEB_ORIGIN="https://example.invalid",
            BFF_CONTEXT_SECRET="shared",
        )
        services = {
            "database": {},
            "worker": {"environment": dict(api)},
            "migrate": {
                "environment": {
                    "TENANT_ID": "apple",
                    "APP_ENV": "production",
                    "DATABASE_URL": "postgresql://owner:other@database/commission",
                }
            },
            "api": {"environment": api, "ports": [{"host_ip": "127.0.0.1"}]},
            "web": {"environment": web, "ports": [{"host_ip": "127.0.0.1"}]},
        }
        preflight.check(services, "apple")
        for config, settings in (
            (api, dict(TENANT_ID="other")),
            (web, dict(ADMIN_API_BASE_URL="https://other.invalid")),
            (api, dict(ADMIN_MFA_JSON="{}")),
            (api, dict(WECHAT_PAY_CONFIG_FILE="other")),
            (web, dict(WEB_ORIGIN="http://localhost")),
            (
                api,
                dict(DATABASE_URL="postgresql://postgres:password@database/commission"),
            ),
            (services["database"], dict(ports=[5432])),
        ):
            with patch.dict(config, settings), self.assertRaises(ValueError):
                preflight.check(services, "apple")
