#!/usr/bin/env bash
set -euo pipefail

repo=li-minjian/Traveller
dev=feature/cloud-run-deployment
main_tracking=refs/remotes/origin/main
dev_tracking="refs/remotes/origin/$dev"

case "$(git remote get-url --push origin)" in
  https://github.com/li-minjian/Traveller|https://github.com/li-minjian/Traveller.git|git@github.com:li-minjian/Traveller.git) ;;
  *) echo "Use the canonical Traveller repository as origin." >&2; exit 1 ;;
esac
git fetch origin main "$dev"
main=$(git rev-parse "$main_tracking")
base=$(git rev-parse "$dev_tracking")
tree=$(git rev-parse "$main^{tree}")
dev_tree=$(git rev-parse "$base^{tree}")
if [[ "$tree" == "$dev_tree" ]]; then
  echo "Protected main and DEV already have the same tree."
  exit 0
fi

# A previous sync is a squash commit, so verify tree ancestry instead of commit ancestry.
if ! git log --first-parent --format=%T "$main" | awk -v expected="$dev_tree" '$0 == expected { found = 1 } END { exit !found }'; then
  echo "DEV contains changes absent from main history. Reconcile them before syncing." >&2
  exit 1
fi

run=$(gh run list -R "$repo" --workflow ci.yml --branch main --event push --commit "$main" --limit 1 --json databaseId --jq '.[0].databaseId // empty')
[[ -n "$run" ]] || { echo "Wait for push CI on main at $main." >&2; exit 1; }
gh run view "$run" -R "$repo" --json headSha,event,conclusion,jobs |
  jq -e --arg sha "$main" 'select(.headSha==$sha and .event=="push" and .conclusion=="success" and ([.jobs[]|select(.name=="Quality Gate")|.conclusion]==["success"]))|.conclusion' >/dev/null
if [[ "${1:-}" == --check ]]; then
  printf 'Verified sync candidate: main %s, DEV base %s, tree %s.\n' "$main" "$base" "$tree"
  exit 0
fi

existing=$(gh pr list -R "$repo" --base "$dev" --state open --json headRefName,url --jq '.[]|select(.headRefName|startswith("ci/sync-dev-"))|.url')
if [[ -n "$existing" ]]; then
  printf 'A DEV sync PR is already open. Use it or close it before creating a newer candidate.\n%s\n' "$existing" >&2
  exit 1
fi
[[ "$(gh api "repos/$repo/branches/main" --jq .commit.sha)" == "$main" &&
   "$(gh api "repos/$repo/branches/feature%2Fcloud-run-deployment" --jq .commit.sha)" == "$base" ]]
branch="ci/sync-dev-${main:0:12}-${base:0:12}"
remote_ref="refs/heads/$branch"
if [[ -n "$(git ls-remote --heads origin "$remote_ref")" ]]; then
  git fetch origin "$remote_ref"
  if [[ "$(git rev-parse 'FETCH_HEAD^{tree}')" != "$tree" ||
        "$(git rev-parse 'FETCH_HEAD^')" != "$base" ]]; then
    echo "The existing sync branch has a different tree or DEV parent." >&2
    exit 1
  fi
else
  commit=$(git commit-tree "$tree" -p "$base" -m "Synchronize Shared DEV with main at $main")
  git push origin "$commit:$remote_ref"
fi
gh pr create -R "$repo" --base "$dev" --head "$branch" --title "Synchronize Shared DEV with main" \
  --body "Exact main commit: $main. DEV base: $base. Tree: $tree. Wait for the full Quality Gate before squash-merging."
