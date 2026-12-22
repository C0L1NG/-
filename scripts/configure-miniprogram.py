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
parser.add_argument("--tenant-id", default="")
args = parser.parse_args()
if args.agent_appid == args.admin_appid:
    parser.error("Agent and admin applications must be distinct")
if args.tenant_id and not re.fullmatch(r"[a-z][a-z0-9-]{1,47}", args.tenant_id):
    parser.error("Invalid tenant id")
if args.tenant_id and args.api_url.rstrip("/") == args.web_url.rstrip("/"):
    parser.error("Use separate API and Web hosts")
for origin in [args.api_url, args.web_url]:
    if not re.fullmatch(r"https://[a-z0-9-]+(?:\.[a-z0-9-]+)+/?", origin):
        parser.error("Use only a public HTTPS hostname, without paths or credentials")
for appid in (args.agent_appid, args.admin_appid):
    if not re.fullmatch("wx[a-fA-F0-9]{16}", appid):
        parser.error("AppIDs must be WeChat wx identifiers")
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
