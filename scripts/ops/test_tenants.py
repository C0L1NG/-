import base64
import json
import os
import secrets
import shutil
import tempfile
import unittest
import uuid
from email.message import Message
from pathlib import Path
from unittest.mock import patch

import fleet
import launch
import monitor


def create(root, name, port):
    fleet.initialize(
        root,
        name,
        name + ".example.invalid",
        name + "-api.example.invalid",
        port,
        port + 1,
    )
    env = root / name / "production.env"
    keys = {
        str(uuid.uuid4()): base64.b32encode(secrets.token_bytes(20)).decode()
        for _ in range(3)
    }
    settings = env.read_text().replace(
        "ADMIN_MFA_JSON=", f"ADMIN_MFA_JSON='{json.dumps(keys)}'"
    )
    for field in (
        "WECHAT_APP_ID",
        "WECHAT_APP_SECRET",
        "ADMIN_WECHAT_APP_ID",
        "ADMIN_WECHAT_APP_SECRET",
    ):
        settings = settings.replace(
            "\n" + field + "=",
            "\n"
            + field
            + "="
            + (
                "wx" + secrets.token_hex(8)
                if field.endswith("ID")
                else secrets.token_hex(16)
            ),
        )
    env.write_text(settings)
    restic = root / name / "restic.env"
    restic.write_text(
        restic.read_text().replace(
            "RESTIC_REPOSITORY=", "RESTIC_REPOSITORY=s3:example.invalid/" + name
        )
    )


class Boundaries(unittest.TestCase):
    @unittest.skipUnless(shutil.which("docker"), "Docker Compose required")
    def test_independent_projects_and_collisions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            create(root, "alpha", 5010)
            create(root, "bravo", 5020)
            self.assertEqual(
                (root / "bravo/production.env").stat().st_mode & 0o777, 0o600
            )
            with self.assertRaises(FileExistsError):
                create(root, "bravo", 5020)
            with patch.dict(
                os.environ, TENANT_ID="foreign", WEB_ORIGIN="https://incorrect.invalid"
            ):
                projects = fleet.inventory(root)
            a, ra, _ = projects["alpha"]
            b, rb, _ = projects["bravo"]
            for left, right, key in [
                (a["api"]["environment"], b["api"]["environment"], "WECHAT_APP_ID"),
                (a["web"]["environment"], b["web"]["environment"], "WEB_ORIGIN"),
                (
                    a["api"]["environment"],
                    b["api"]["environment"],
                    "PAYMENT_WEBHOOK_SECRET",
                ),
                (a["api"]["environment"], b["api"]["environment"], "JWT_SECRET"),
                (a["web"]["ports"][0], b["api"]["ports"][0], "published"),
                (ra, rb, "RESTIC_REPOSITORY"),
            ]:
                with patch.dict(right, {key: left[key]}), self.assertRaises(ValueError):
                    fleet.independent(projects)
            (root / "alpha/operations.env").chmod(0o644)
            with self.assertRaises(ValueError):
                fleet.inventory(root)

    def test_release_rejects_wrong_or_stale_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp)
            for name in ("backup", "restore-check"):
                monitor.save(
                    state / name, dict(action=name, tenant="alpha", snapshot="a" * 64)
                )
            launch.recovery_evidence("alpha", state, "a" * 64)
            for tenant, snapshot in [("alpha", "b" * 64), ("bravo", "a" * 64)]:
                with self.assertRaises(ValueError):
                    launch.recovery_evidence(tenant, state, snapshot)
            os.utime(state / "backup", (10, 10))
            with self.assertRaises(ValueError):
                launch.recovery_evidence("alpha", state, "a" * 64)

    def test_public_origins_must_identify_correct_tenant_and_hide_diagnostics(self):
        def response(req, timeout):
            from contextlib import nullcontext
            from types import SimpleNamespace

            headers = Message()
            headers["X-Folio-Tenant"] = "alpha"
            headers["Cache-Control"] = "no-store"
            headers["Content-Type"] = (
                "text/html" if req.selector == "/login" else "application/json"
            )
            status = (
                200
                if req.selector == "/login"
                else 401
                if req.selector.startswith("/api/")
                else 404
            )
            return nullcontext(SimpleNamespace(headers=headers, status=status))

        with patch("launch.build_opener") as opener:
            opener.return_value.open.side_effect = response
            launch.public_checks("alpha", "https://web.invalid", "https://api.invalid")
            with self.assertRaises(ValueError):
                launch.public_checks(
                    "wrong", "https://web.invalid", "https://api.invalid"
                )

    def test_repository_is_pinned_before_stream(self):
        import manage

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            create(root, "alpha", 5001)
            create(root, "bravo", 5011)
            state = root / "state" / "alpha"
            state.mkdir(parents=True)
            with (
                patch.dict(
                    os.environ,
                    FOLIO_TENANT_ROOT=tmp,
                    RESTIC_ENV_FILE=str(root / "bravo/restic.env"),
                ),
                patch.object(manage, "run") as run,
            ):
                with self.assertRaises(ValueError):
                    manage.repository_guard("alpha", state, "backup")
                run.assert_not_called()
                os.environ["RESTIC_ENV_FILE"] = str(root / "alpha/restic.env")
                run.return_value = json.dumps({"id": "a" * 64})
                manage.repository_guard("alpha", state, "init")
                manage.repository_guard("alpha", state, "backup")
                run.return_value = json.dumps({"id": "b" * 64})
                with self.assertRaises(ValueError):
                    manage.repository_guard("alpha", state, "restore-check")

    def test_runtime_rejects_old_file_and_foreign_mount(self):
        import hashlib

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, FOLIO_TENANT_ROOT=tmp),
            patch.object(launch, "run") as run,
        ):
            folder = Path(tmp) / "alpha"
            folder.mkdir()
            path = folder / "wechat-pay.json"
            path.write_bytes(b"{}")
            path.chmod(0o600)
            env = dict(
                TENANT_ID="alpha", WECHAT_PAY_CONFIG_FILE="/run/secrets/wechat_pay"
            )
            mount = dict(
                Destination=env["WECHAT_PAY_CONFIG_FILE"], Source=str(path), RW=False
            )
            container = dict(Id="test", Mounts=[mount])
            run.return_value = json.dumps(
                dict(
                    tenant="alpha",
                    automatic=False,
                    fingerprint=hashlib.sha256(path.read_bytes()).hexdigest(),
                )
            )
            launch.runtime_check(container, env)
            path.write_bytes(b'{"transfer":{"scene_id":"1"}}')
            with self.assertRaises(ValueError):
                launch.runtime_check(container, env)
            mount["Source"] = tmp
            with self.assertRaises(ValueError):
                launch.runtime_check(container, env)

    def test_native_registration_precedes_writes(self):
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ("miniprogram", "admin_miniprogram"):
                (root / folder).mkdir()
                (root / folder / "project.config.json").write_text("{}")
            (root / "scripts").mkdir()
            script = Path(__file__).resolve().parents[1] / "configure-miniprogram.py"
            shutil.copy(script, root / "scripts")
            registry = root / "registry.json"
            spec = dict(
                api="https://a.invalid",
                web="https://b.invalid",
                agent="wx" + "1" * 16,
                admin="wx" + "2" * 16,
            )
            registry.write_text(json.dumps({"alpha": spec}))
            args = [
                sys.executable,
                str(root / "scripts" / script.name),
                "--registry",
                str(registry),
                "--api-url",
                spec["api"],
                "--web-url",
                spec["web"],
                "--agent-appid",
                spec["agent"],
                "--admin-appid",
                spec["admin"],
                "--tenant-id",
            ]
            self.assertNotEqual(
                subprocess.run([*args, "bravo"], capture_output=True).returncode, 0
            )
            self.assertFalse((root / "miniprogram/config.js").exists())
            subprocess.run([*args, "alpha"], check=True, capture_output=True)
            for folder in ("miniprogram", "admin_miniprogram"):
                self.assertIn("alpha", (root / folder / "config.js").read_text())
