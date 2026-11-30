#!/usr/bin/env bash
set -euo pipefail

fail() {
  echo "$1" >&2
  exit 1
}

if [[ "${GITHUB_REPOSITORY_ID:-}" != 1418649544 ||
      "${GITHUB_REF:-}" != refs/heads/feature/cloud-run-deployment ||
      "${GITHUB_REF_PROTECTED:-}" != true ]]; then
  fail "Shared DEV requires the protected Traveller deployment branch."
fi

if [[ ! "${RELEASE_SHA:-}" =~ ^[0-9a-f]{40}$ || "$RELEASE_SHA" != "${GITHUB_SHA:-}" ]]; then
  fail "Supply the exact full commit SHA for the selected DEV ref."
fi

case "${GITHUB_EVENT_NAME:-}" in
  push)
    run_id=$GITHUB_RUN_ID
    attempt=$GITHUB_RUN_ATTEMPT
    run=$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$run_id")
    jq -e --arg sha "$RELEASE_SHA" --argjson attempt "$attempt" --argjson id "$run_id" '
      .path == ".github/workflows/ci.yml" and .head_branch == "feature/cloud-run-deployment" and
      .head_sha == $sha and .event == "push" and .status == "in_progress" and
      .run_attempt == $attempt and .id == $id
    ' <<< "$run" >/dev/null || fail "Automatic deploy must be called by the current protected push CI attempt."
    ;;
  workflow_dispatch)
    workflow="repos/$GITHUB_REPOSITORY/actions/workflows/ci.yml/runs"
    run=$(gh api -X GET "$workflow" -f event=push -f branch="${GITHUB_REF#refs/heads/}" \
      -f head_sha="$RELEASE_SHA" -F per_page=1)
    run_and_attempt=$(jq -er --arg sha "$RELEASE_SHA" '
      .workflow_runs[0]
      | select(.head_sha == $sha and .event == "push" and .status == "completed" and .conclusion == "success")
      | [.id, .run_attempt]
      | select(all(.[]; type == "number" and . > 0))
      | @tsv
    ' <<< "$run") || fail "The exact commit needs a completed and successful push CI run."
    read -r run_id attempt <<< "$run_and_attempt"
    ;;
  *) fail "This workflow requires a protected push or manual dispatch." ;;
esac

gh api --paginate "repos/$GITHUB_REPOSITORY/actions/runs/$run_id/attempts/$attempt/jobs" \
  | jq -es '[.[].jobs[] | select(.name == "Quality Gate") | .conclusion] == ["success"]' \
    > /dev/null || fail "The exact CI attempt must contain one successful Quality Gate."

echo "Verified CI for $RELEASE_SHA in Actions run $run_id (attempt $attempt)." >> "$GITHUB_STEP_SUMMARY"
