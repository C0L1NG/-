#!/usr/bin/env bash
# Simulate GitHub and GHCR locally without credentials or network access.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/scripts" "$tmp/docs/operations"
cp compose.yaml .env.example "$tmp/"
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
  unset BACKEND_IMAGE WEB_IMAGE
  export POSTGRES_PASSWORD=example BFF_CONTEXT_SECRET=example
  docker_config=$("$docker_path" compose --env-file .env.example --env-file release-images.env config --images)
  for service in backend web; do
    grep -Fq "ghcr.io/testowner/folio-$service@sha256:" <<< "$docker_config"
  done
)
rm published
git -c user.name=CI -c user.email=test@example.invalid -c commit.gpgsign=false commit --allow-empty -qm unmerged
GITHUB_SHA=$(git rev-parse HEAD)
git tag --no-sign -f "$GITHUB_REF_NAME"
reject
