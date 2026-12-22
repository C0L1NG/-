#!/usr/bin/env bash
# Start only prepared images and a provisioned database. Never delete data on failure.
set -euo pipefail
options=(-f compose.yaml "$@")
stack() { docker compose "${options[@]}" "$@"; }
python3 scripts/ops/preflight.py "${options[@]}"
stack up --detach --no-build --pull never --wait --wait-timeout 150
api=$(stack port api 3000)
web=$(stack port web 3001)
python3 scripts/probe-stack.py "http://$api" "http://$web"
