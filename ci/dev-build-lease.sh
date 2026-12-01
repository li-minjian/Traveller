#!/usr/bin/env bash
set -euo pipefail

if [[ "${GITHUB_REPOSITORY_ID:-}" != 1418649544 ||
      "${GITHUB_REF:-}" != refs/heads/feature/cloud-run-deployment ||
      "${GITHUB_REF_PROTECTED:-}" != true ||
      ! "${GITHUB_SHA:-}" =~ ^[0-9a-f]{40}$ ]]; then
  echo "Shared DEV lease requires the protected Traveller deployment branch." >&2
  exit 1
fi

repo="repos/$GITHUB_REPOSITORY"
tag=tags/ci/dev-build-lease
case "$1" in
  acquire)
    if ! gh api -X POST "$repo/git/refs" -f ref="refs/$tag" -f sha="$GITHUB_SHA" >/dev/null; then
      echo "Could not acquire the DEV build lease. Reconcile any previous release before retrying." >&2
      exit 1
    fi
    echo "Acquired the Shared DEV build lease for $GITHUB_SHA."
    ;;
  release)
    held_sha=$(gh api "$repo/git/ref/$tag" --jq .object.sha)
    if [[ "$held_sha" != "$GITHUB_SHA" ]]; then
      echo "The DEV build lease belongs to another commit." >&2
      exit 1
    fi
    gh api -X DELETE "$repo/git/refs/$tag"
    echo "Released the Shared DEV build lease."
    ;;
  *) exit 2 ;;
esac
