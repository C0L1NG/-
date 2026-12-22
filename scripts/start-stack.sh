#!/usr/bin/env bash
# Start only prepared images and a provisioned database. Never delete data on failure.
set -euo pipefail
options=(-f compose.yaml "$@")
stack() { docker compose "${options[@]}" "$@"; }
python3 scripts/ops/preflight.py "${options[@]}"
stack up --detach --no-build --pull never --wait --wait-timeout 150
api=$(stack port api 3000)
web=$(stack port web 3001)
routes=$(stack config --format json | python3 -c 'import json,sys
spec=json.load(sys.stdin)["services"]
a=spec["api"]["environment"]
print(a.get("TENANT_ID") or "-",a.get("API_ORIGIN") or "-",spec["web"]["environment"]["WEB_ORIGIN"])')
read -r tenant api_origin web_origin <<<"$routes"
python3 scripts/probe-stack.py "http://$api" "http://$web" --tenant "$tenant" --api-origin "$api_origin" --web-origin "$web_origin"
