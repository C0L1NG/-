#!/usr/bin/env bash
# Simulate GitHub and GHCR locally without credentials or network access.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/scripts" "$tmp/docs/operations"
cp compose.yaml compose.wechatpay.yaml .env.example "$tmp/"
mkdir -p "$tmp/scripts/ops"
cp scripts/ops/{preflight,manage,monitor,recovery,fleet,launch}.py "$tmp/scripts/ops/"
cp -R scripts/ops/systemd "$tmp/scripts/ops/"
cp docs/operations/commerce.md docs/operations/tenants.md docs/operations/production.md "$tmp/docs/operations/"
cp scripts/{publish-images.sh,runtime-grants.sql,start-stack.sh,probe-stack.py} "$tmp/scripts/"
cp docs/operations/runbook.md "$tmp/docs/operations/"
cd "$tmp"
docker_path=$(command -v docker)
export PATH="$PWD/bin:$PATH"
export GITHUB_REPOSITORY_OWNER=TestOwner GITHUB_REPOSITORY=TestOwner/test
export GITHUB_ACTOR=test GH_TOKEN=fake GITHUB_REF_NAME=v1.2.3 GITHUB_REF_TYPE=tag
cat > bin/docker <<'MOCK'
#!/usr/bin/env bash
set -eu
case "$1" in
  login) [[ $(cat) == fake ]] ;;
  push)
    [[ ${FAIL_WEB:-} != 1 || $2 != *folio-web:* ]] || exit 1
    [[ ${NO_DIGEST:-} == 1 ]] || printf 'v1.2.3: digest: sha256:%064d size: 123\n' 1
    ;;
  load|tag|logout) ;;
  *) exit 1 ;;
esac
MOCK
cat > bin/gh <<'MOCK'
#!/usr/bin/env bash
set -eu
[[ "$1 $2 $3" == "release create v1.2.3" && -f folio-deploy.tar.gz && -f SHA256SUMS ]] || exit 1
touch published
MOCK
chmod +x bin/*
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR
git init -q
git -c user.name=CI -c user.email=test@example.invalid -c commit.gpgsign=false commit --allow-empty -qm test
GITHUB_SHA=$(git rev-parse HEAD)
export GITHUB_SHA
git tag --no-sign "$GITHUB_REF_NAME"
git update-ref refs/remotes/origin/main "$GITHUB_SHA"
reject() {
  if env "$@" bash scripts/publish-images.sh --publish >/dev/null 2>&1 || [[ -e published ]]; then
    echo "Unexpected release with $*" >&2
    exit 1
  fi
}
reject GITHUB_REF_TYPE=branch
reject GITHUB_REF_NAME=v1.2
reject GITHUB_SHA=invalid
reject FAIL_WEB=1
reject NO_DIGEST=1
bash scripts/publish-images.sh --check
bash scripts/publish-images.sh --publish
test -f published
sha256sum -c SHA256SUMS
mkdir bundle
tar xzf folio-deploy.tar.gz -C bundle
[[ $(cat bundle/REVISION) == "$GITHUB_SHA" ]] || exit 1
for service in backend web; do
  grep -Eq "^$(echo "$service" | tr '[:lower:]' '[:upper:]')_IMAGE=ghcr.io/testowner/folio-$service@sha256:[0-9a-f]{64}$" bundle/release-images.env
done
(
  cd bundle
  test -f scripts/ops/systemd/folio-monitor.timer
  test -f scripts/ops/manage.py
  test -f scripts/ops/launch.py
  test -f scripts/ops/fleet.py
  test -f docs/operations/tenants.md
  for unit in backup monitor restore-check; do
    test -f "scripts/ops/systemd/folio-$unit@.service"
    test -f "scripts/ops/systemd/folio-$unit@.timer"
  done
  test -f compose.wechatpay.yaml
  unset BACKEND_IMAGE WEB_IMAGE
  export POSTGRES_PASSWORD=example BFF_CONTEXT_SECRET=example
  docker_config=$("$docker_path" compose --env-file .env.example --env-file release-images.env config --images)
  for service in backend web; do
    grep -Fq "ghcr.io/testowner/folio-$service@sha256:" <<< "$docker_config"
  done
  # Exercise the exact release files and real Compose CLI without starting services.
  export PATH="${PATH#*:}" APP_ENV=production WEB_ORIGIN=https://example.invalid
  export COMPOSE_PROJECT_NAME=folio-pack TENANT_ID=folio-pack API_ORIGIN=https://api.example.invalid AGENT_REFERRAL_BASE_URL=https://example.invalid/register
  export COMPOSE_DATABASE_URL=postgresql://commission_app:temporary_app@database:5432/commission
  export COMPOSE_MIGRATION_DATABASE_URL=postgresql://postgres:temporary_owner@database:5432/commission
  ADMIN_MFA_JSON=$(python3 -c 'import base64,json,secrets,uuid;print(json.dumps({str(uuid.uuid4()):base64.b32encode(secrets.token_bytes(20)).decode() for _ in range(2)}))')
  export ADMIN_MFA_JSON
  export PAYMENT_WEBHOOK_SECRET='' WECHAT_PAY_CONFIG_PATH="$PWD/wechat-pay.json"
  touch "$WECHAT_PAY_CONFIG_PATH"
  preflight=(python3 scripts/ops/preflight.py -f compose.yaml -f compose.wechatpay.yaml --env-file .env.example --env-file release-images.env)
  "${preflight[@]}"
  if WEB_IMAGE=unverified:latest "${preflight[@]}" >/dev/null 2>&1; then
    echo "Accepted an image override in a release" >&2
    exit 1
  fi
)
rm published
git -c user.name=CI -c user.email=test@example.invalid -c commit.gpgsign=false commit --allow-empty -qm unmerged
GITHUB_SHA=$(git rev-parse HEAD)
git tag --no-sign -f "$GITHUB_REF_NAME"
reject
