"""Create isolated tenant settings and detect cross-project reuse without printing secrets."""

import argparse
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
from urllib.parse import unquote, urlsplit

from preflight import check

NAME = r"[a-z][a-z0-9-]{1,47}"


def initialize(root, name, web, api, web_port, api_port):
    if not re.fullmatch(NAME, name) or not root.is_absolute():
        raise ValueError("Invalid project name or root")
    if web == api or not all(
        re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", h) for h in (web, api)
    ):
        raise ValueError("Two distinct DNS names required")
    if web_port == api_port or not all(
        1024 <= port <= 65535 for port in (web_port, api_port)
    ):
        raise ValueError("Two distinct loopback ports required")
    folder = root / name
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)

    def write(file, body):
        with (folder / file).open("x") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(body)

    owner = secrets.token_hex(32)
    write(
        "production.env",
        f"""APP_ENV=production
TENANT_ID={name}
WEB_ORIGIN=https://{web}
API_ORIGIN=https://{api}
AGENT_REFERRAL_BASE_URL=https://{web}/register
API_PORT={api_port}
WEB_PORT={web_port}
POSTGRES_PASSWORD={owner}
COMPOSE_DATABASE_URL=postgresql://commission_app:{secrets.token_hex(32)}@database/commission
COMPOSE_MIGRATION_DATABASE_URL=postgresql://postgres:{owner}@database/commission
JWT_SECRET={secrets.token_hex(32)}
JWT_ISSUER=folio-{name}
BFF_CONTEXT_SECRET={secrets.token_hex(32)}
ADMIN_MFA_JSON=
WECHAT_APP_ID=
WECHAT_APP_SECRET=
ADMIN_WECHAT_APP_ID=
ADMIN_WECHAT_APP_SECRET=
PAYMENT_WEBHOOK_SECRET={secrets.token_hex(32)}
# WECHAT_PAY_CONFIG_PATH={folder}/wechat-pay.json
""",
    )
    write(
        "operations.env",
        f"""COMPOSE_PROJECT_NAME={name}
COMPOSE_FILE=compose.yaml
COMPOSE_ENV_FILES={folder}/production.env,/opt/folio/current/release-images.env
FOLIO_TENANT_ROOT={root}
FOLIO_STATE_DIR=/var/lib/folio
RESTIC_ENV_FILE={folder}/restic.env
ALERT_WEBHOOK_URL=
""",
    )
    write(
        "restic.env", f"RESTIC_REPOSITORY=\nRESTIC_PASSWORD={secrets.token_hex(32)}\n"
    )
    print(
        f"Prepared {name}. Complete merchant, MFA, alert and backup settings before launch."
    )


def private(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("Tenant credentials require private, regular files")
    return path


def fields(path):
    return dict(
        line.split("=", 1)
        for line in private(path).read_text().splitlines()
        if line and not line.startswith("#")
    )


def read_project(folder):
    name = folder.name
    if not re.fullmatch(NAME, name) or folder.is_symlink():
        raise ValueError("Invalid project directory")
    env = private(folder / "production.env")
    ops = fields(folder / "operations.env")
    restic = fields(folder / "restic.env")
    if (
        ops.get("COMPOSE_PROJECT_NAME") != name
        or ops.get("RESTIC_ENV_FILE") != str(folder / "restic.env")
        or ops.get("COMPOSE_ENV_FILES", "").split(",")[0] != str(env)
    ):
        raise ValueError("Mismatched scheduled operations project")
    files = ops["COMPOSE_FILE"].split(":")
    if files not in (["compose.yaml"], ["compose.yaml", "compose.wechatpay.yaml"]):
        raise ValueError("Unexpected Compose overrides")
    args = ["docker", "compose", "-p", name, "--env-file", str(env)]
    for file in files:
        args += ["-f", file]
    process_env = {
        k: os.environ[k] for k in ("HOME", "PATH", "DOCKER_CONFIG") if k in os.environ
    }
    raw = subprocess.run(
        [*args, "config", "--format", "json"],
        env=process_env,
        capture_output=True,
        check=True,
        timeout=20,
    ).stdout
    spec = json.loads(raw)
    services = spec["services"]
    if services["api"]["environment"]["APP_ENV"] != "production":
        raise ValueError("Tenant registry includes a non-production project")
    check(services, name)
    merchant = {}
    if "compose.wechatpay.yaml" in files:
        cfg = Path(spec["secrets"]["wechat_pay"]["file"])
        if cfg.resolve() != (folder / "wechat-pay.json").resolve():
            raise ValueError("Merchant file outside tenant directory")
        merchant = json.loads(private(cfg).read_bytes())
        if (
            merchant.get("tenant_id") != name
            or merchant.get("app_id") != services["api"]["environment"]["WECHAT_APP_ID"]
        ):
            raise ValueError("Merchant identity mismatch")
    return services, restic, merchant


def independent(projects):
    # All comparisons stay in process. Never display the compared values.
    used = set()

    def register(kind, value):
        if not value or (kind, value) in used:
            raise ValueError(f"Missing or reused tenant {kind}")
        used.add((kind, value))

    if not projects:
        raise ValueError("No configured projects")
    for services, restic, merchant in projects.values():
        api = services["api"]["environment"]
        register("origin", api["API_ORIGIN"])
        register("origin", services["web"]["environment"]["WEB_ORIGIN"])
        for role in ["api", "web"]:
            ports = services[role]["ports"]
            if (
                len(ports) != 1
                or not str(ports[0].get("published", "")).isdigit()
                or not 1 <= int(ports[0]["published"]) <= 65535
            ):
                raise ValueError("Fixed tenant ports required")
            register("port", str(ports[0]["published"]))
        for name in ("WECHAT_APP_ID", "ADMIN_WECHAT_APP_ID"):
            if not re.fullmatch(r"wx[a-fA-F0-9]{16}", api.get(name, "")):
                raise ValueError("Invalid WeChat app identifier")
            register("WeChat app", api[name].lower())
        for name in (
            "JWT_SECRET",
            "BFF_CONTEXT_SECRET",
            "WECHAT_APP_SECRET",
            "ADMIN_WECHAT_APP_SECRET",
        ):
            register("secret", api.get(name))
        for seed in json.loads(api["ADMIN_MFA_JSON"]).values():
            register("secret", seed)
        for service in ("api", "migrate"):
            register(
                "secret",
                unquote(
                    urlsplit(services[service]["environment"]["DATABASE_URL"]).password
                ),
            )
        if merchant:
            register("merchant", merchant.get("merchant_id"))
            register("secret", merchant.get("api_v3_key"))
            if merchant.get("merchant_private_key_pem"):
                register("secret", merchant["merchant_private_key_pem"])
        else:
            register("secret", api.get("PAYMENT_WEBHOOK_SECRET"))
        register("backup repository", restic.get("RESTIC_REPOSITORY", "").rstrip("/"))
        register("secret", restic.get("RESTIC_PASSWORD"))


def inventory(root):
    projects = {
        folder.name: read_project(folder)
        for folder in sorted(root.iterdir())
        if folder.is_dir()
    }
    independent(projects)
    return projects


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("/etc/folio/tenants"))
    commands = parser.add_subparsers(dest="action", required=True)
    setup = commands.add_parser("init")
    setup.add_argument("name")
    for kind in ("web", "api"):
        setup.add_argument("--" + kind, required=True)
        setup.add_argument("--" + kind + "-port", type=int, required=True)
    commands.add_parser("check")
    commands.add_parser("app-registry")
    args = parser.parse_args()
    try:
        if args.action == "init":
            initialize(
                args.root, args.name, args.web, args.api, args.web_port, args.api_port
            )
        elif args.action == "app-registry":
            public = {}
            for name, (services, _, _) in inventory(args.root).items():
                api = services["api"]["environment"]
                public[name] = dict(
                    api=api["API_ORIGIN"],
                    web=services["web"]["environment"]["WEB_ORIGIN"],
                    agent=api["WECHAT_APP_ID"],
                    admin=api["ADMIN_WECHAT_APP_ID"],
                )
            print(json.dumps(public))
        else:
            print(f"Verified {len(inventory(args.root))} tenant configurations")
    except Exception as exc:
        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
        raise SystemExit("Tenant configuration rejected: " + reason) from None
