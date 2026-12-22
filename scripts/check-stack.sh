#!/usr/bin/env bash
# Disposable integration test only. Never use the developer's project, .env or ports.
set -euo pipefail
cd "$(dirname "$0")/.."
project="folio-ci-$(openssl rand -hex 8)"
export BACKEND_IMAGE="${BACKEND_IMAGE:-$project-backend:check}"
export WEB_IMAGE="${WEB_IMAGE:-$project-web:check}"
export API_PORT=0 WEB_PORT=0 APP_ENV=production
export WEB_ORIGIN=https://example.invalid AGENT_REFERRAL_BASE_URL=https://example.invalid/register
export WECHAT_APP_ID='' WECHAT_APP_SECRET='' ADMIN_WECHAT_APP_ID='' ADMIN_WECHAT_APP_SECRET=''
PAYMENT_WEBHOOK_SECRET=$(openssl rand -hex 32)
export PAYMENT_WEBHOOK_SECRET JWT_ISSUER=ci JWT_AUDIENCE=agent ADMIN_JWT_AUDIENCE=admin
ADMIN_MFA_JSON=$(python3 -c 'import base64,json,secrets,uuid;print(json.dumps({str(uuid.uuid4()):base64.b32encode(secrets.token_bytes(20)).decode() for _ in range(2)}))')
export ADMIN_MFA_JSON
POSTGRES_PASSWORD=$(openssl rand -hex 24)
app_password=$(openssl rand -hex 24)
JWT_SECRET=$(openssl rand -hex 32)
BFF_CONTEXT_SECRET=$(openssl rand -hex 32)
export POSTGRES_PASSWORD JWT_SECRET BFF_CONTEXT_SECRET
export COMPOSE_DATABASE_URL="postgresql://commission_app:$app_password@database:5432/commission"
export COMPOSE_MIGRATION_DATABASE_URL="postgresql://postgres:$POSTGRES_PASSWORD@database:5432/commission"

empty_env=$(mktemp)
stack() {
  docker compose --env-file "$empty_env" -p "$project" -f compose.yaml "$@"
}
cleanup() {
  result=$?
  trap - EXIT
  if ((result != 0)); then
    stack ps --all || true
    stack logs --no-color --tail 100 || true
    for id in $(stack ps --all --quiet); do
      docker inspect -f '{{.Name}} {{.State.Status}} {{if .State.Health}}{{json .State.Health}}{{end}}' "$id" || true
    done
  fi
  stack down --volumes --remove-orphans --timeout 15 || result=1
  rm -f "$empty_env"
  exit "$result"
}
trap cleanup EXIT
stack config --quiet
if [[ ${1:-} != --no-build ]]; then
  stack build migrate web
fi
stack up --detach --no-build --wait --wait-timeout 90 database
stack run --rm --no-deps migrate
stack run --rm --no-deps migrate python tools/migrate.py check

# Test the same restricted runtime role as the deployment runbook.
stack exec -T database psql -X -v ON_ERROR_STOP=1 -U postgres -d commission <<SQL
CREATE ROLE commission_app LOGIN PASSWORD '$app_password';
SQL
stack exec -T database psql -X -v ON_ERROR_STOP=1 -U postgres -d commission < scripts/runtime-grants.sql

# Re-running the migration on startup must be safe. A failed migration, exited
# container or missing worker cycle must fail the job before probing HTTP.
bash scripts/start-stack.sh --env-file "$empty_env" -p "$project"
if [[ ${CHECK_OPERATIONS:-0} == 1 ]]; then
  bash scripts/ops/exercise.sh "$project" "$empty_env"
fi
