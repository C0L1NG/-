"""Configure both native projects without committing merchant secrets."""

import argparse
import json
import re
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--agent-appid", required=True)
parser.add_argument("--admin-appid", required=True)
parser.add_argument("--api-url", required=True)
parser.add_argument("--web-url", required=True)
parser.add_argument("--tenant-id", required=True)
parser.add_argument("--registry", type=Path, required=True)
args = parser.parse_args()
if args.agent_appid.lower() == args.admin_appid.lower():
    parser.error("Agent and admin applications must be distinct")
if not re.fullmatch(r"[a-z][a-z0-9-]{1,47}", args.tenant_id):
    parser.error("Invalid tenant id")
if args.tenant_id and args.api_url.rstrip("/") == args.web_url.rstrip("/"):
    parser.error("Use separate API and Web hosts")
for origin in [args.api_url, args.web_url]:
    if not re.fullmatch(r"https://[a-z0-9-]+(?:\.[a-z0-9-]+)+/?", origin):
        parser.error("Use only a public HTTPS hostname, without paths or credentials")
for appid in (args.agent_appid, args.admin_appid):
    if not re.fullmatch("wx[a-fA-F0-9]{16}", appid):
        parser.error("AppIDs must be WeChat wx identifiers")
expected = json.loads(args.registry.read_text()).get(args.tenant_id)
if expected != dict(
    api=args.api_url.rstrip("/"),
    web=args.web_url.rstrip("/"),
    agent=args.agent_appid,
    admin=args.admin_appid,
):
    parser.error("Build targets do not match the registered tenant")
root = Path(__file__).resolve().parents[1]
for folder, appid in [
    ("miniprogram", args.agent_appid),
    ("admin_miniprogram", args.admin_appid),
]:
    config = root / folder / "project.config.json"
    value = json.loads(config.read_text())
    value["appid"] = appid
    config.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    (root / folder / "config.js").write_text(
        "module.exports = { API_BASE_URL: "
        + json.dumps(args.api_url.rstrip("/"))
        + ", WEB_BASE_URL: "
        + json.dumps(args.web_url.rstrip("/"))
        + ", TENANT_ID: "
        + json.dumps(args.tenant_id)
        + " }\n"
    )
print("AppIDs configured. Validate both projects in WeChat developer tools.")
