#!/usr/bin/env bash
# Operate only on check-stack.sh's random disposable project.
set -euo pipefail
[[ $1 =~ ^folio-ci-[0-9a-f]{16}$ ]] || exit 1
export COMPOSE_PROJECT_NAME=$1 COMPOSE_ENV_FILES=$2 COMPOSE_FILE=compose.yaml
export FOLIO_TEST_VOLUME="$1-backup" ALERT_WEBHOOK_URL=''
umask 077
temp=$(mktemp -d)
mkdir -p "$temp/$1"
export FOLIO_TENANT_ROOT="$temp" FOLIO_STATE_DIR="$temp" RESTIC_ENV_FILE="$temp/$1/restic.env"
trap 'docker volume rm "$FOLIO_TEST_VOLUME" >/dev/null; rm -rf "$temp"' EXIT
docker volume create "$FOLIO_TEST_VOLUME" >/dev/null
printf 'RESTIC_REPOSITORY=/repo\nRESTIC_PASSWORD=%s\n' "$(openssl rand -hex 32)" > "$RESTIC_ENV_FILE"
python3 scripts/ops/exercise_tls.py
python3 scripts/ops/exercise_payments.py
for action in init backup restore-check; do
  python3 scripts/ops/manage.py "$action"
done
# Match deployed image IDs, environment and restore evidence to this project.
python3 - <<'PYTHON'
import json,os,sys
from pathlib import Path
sys.path.insert(0,"scripts/ops")
from launch import running,recovery_evidence
from recovery import run,latest
tenant=os.environ["COMPOSE_PROJECT_NAME"]
dc=["docker","compose","-p",tenant]
services=json.loads(run(*dc,"config","--format","json"))["services"]
running(dc,services)
recovery_evidence(tenant,Path(os.environ["FOLIO_STATE_DIR"])/tenant,latest(tenant))
print("Verified running images and tenant-specific recovery evidence")
PYTHON
# Trip the same stale-backup rule that runs on the server, then restore its marker.
mv "$temp/$1/backup" "$temp/held"
result=0
python3 scripts/ops/manage.py monitor > "$temp/alert" || result=$?
test "$result" = 1
python3 -c 'import json,sys; sys.exit("backup_stale" not in json.load(sys.stdin)["active"])' < "$temp/alert"
mv "$temp/held" "$temp/$1/backup"
echo "Detected missing backup heartbeat"
# Ambient shared-runner load is recorded, never used as a production benchmark.
result=0
python3 scripts/ops/manage.py monitor > "$temp/report" || result=$?
cat "$temp/report"
if ((result == 0)); then
  grep -q '"status": "recovered"' "$temp/report"
else
  test "$result" = 1
  python3 - "$temp/report" <<'PYTHON'
import json, sys
active=set(json.load(open(sys.argv[1]))["active"])
if not active or active - {"load_pct", "memory_pct", "disk_pct"}:
    raise SystemExit(1)
PYTHON
fi
