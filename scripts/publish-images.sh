#!/usr/bin/env bash
# Run only in the gated release job. A normal branch build never logs into GHCR.
set -euo pipefail
tag=${GITHUB_REF_NAME:?Missing version tag}
if [[ ${GITHUB_REF_TYPE:-} != tag || ! $tag =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]; then
  echo "Expected a vMAJOR.MINOR.PATCH tag" >&2
  exit 1
fi
sha=$(git rev-parse HEAD)
tag_sha=$(git rev-parse "refs/tags/$tag^{commit}")
if [[ $sha != "${GITHUB_SHA:?}" ]] || [[ $tag_sha != "$sha" ]]; then
  echo "Checkout, event and tag revisions must match" >&2
  exit 1
fi
git merge-base --is-ancestor "$sha" refs/remotes/origin/main || {
  echo "Only a commit on main may be released" >&2
  exit 1
}
case "${1:-}" in
  --check) exit 0 ;;
  --publish) ;;
  *) echo "Expected --check or --publish" >&2; exit 2 ;;
esac

owner=${GITHUB_REPOSITORY_OWNER:?}
registry="ghcr.io/$(printf '%s' "$owner" | tr '[:upper:]' '[:lower:]')"
push_log=$(mktemp)
docker load -i images.tar.gz
printf '%s' "${GH_TOKEN:?}" | docker login ghcr.io --username "${GITHUB_ACTOR:?}" --password-stdin
trap 'rm -f "$push_log"; docker logout ghcr.io >/dev/null || true' EXIT
: > release-images.env
for service in backend web; do
  image="$registry/folio-$service"
  docker tag "folio-$service:check" "$image:$tag"
  docker push "$image:$tag" | tee "$push_log"
  digest=$(sed -nE 's/^.*digest: (sha256:[0-9a-f]{64}) size:.*$/\1/p' "$push_log")
  [[ $digest =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "Missing registry digest for $service" >&2; exit 1; }
  key=$(printf '%s' "$service" | tr '[:lower:]' '[:upper:]')
  printf '%s_IMAGE=%s@%s\n' "$key" "$image" "$digest" >> release-images.env
done
printf '%s\n' "$sha" > REVISION
tar czf folio-deploy.tar.gz compose.yaml compose.wechatpay.yaml .env.example release-images.env REVISION \
  scripts/runtime-grants.sql scripts/start-stack.sh scripts/probe-stack.py docs/operations/runbook.md \
  scripts/ops/{preflight,manage,monitor,recovery,fleet,launch}.py scripts/ops/systemd docs/operations/production.md docs/operations/commerce.md docs/operations/tenants.md
sha256sum folio-deploy.tar.gz > SHA256SUMS
gh release create "$tag" --verify-tag --generate-notes --title "Folio $tag" \
  --repo "$GITHUB_REPOSITORY" folio-deploy.tar.gz SHA256SUMS
